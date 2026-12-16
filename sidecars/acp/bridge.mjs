// Private stdio bridge. The Python host supplies the executable at startup only.
import { createInterface } from 'node:readline'
import { AcpClient, ACP_CLIENT_VERSION, createTurnSpendAccumulator, DEFAULT_RUNTIME_REGISTRY } from '@yitom/acp-client'

// Reserve stdout for the host protocol, including during SDK startup.
console.info = console.log = () => {}
const [channel, command, ...args] = process.argv.slice(2)
if (!['codex-native', 'opencode-v2'].includes(channel) || !command || ACP_CLIENT_VERSION !== '0.4.9') process.exit(2)
const native = channel === 'codex-native'
const manifest = { id: 'news-opencode', name: 'OpenCode', description: 'News editor',
  command, args, requiredEnvKeys: [] }
const runtime = native ? { ...DEFAULT_RUNTIME_REGISTRY.resolve('codex-native'),
  spawn: { resolveCommand: () => ({command, args}) } } : manifest
// Native calls preserve Codex input blocks. Each SDK delta belongs to one active turn.
const turns = new Map()
const calls = new Map()
const sessions = new Map()
let sequence = 0
let connected = false
let closing = false

function send(value) {
  process.stdout.write(JSON.stringify({ jsonrpc: '2.0', ...value }) + '\n')
}

function ask(method, params, signal, denied) {
  if (signal?.aborted || closing) return Promise.resolve(denied)
  const id = 'host-' + ++sequence
  return new Promise(resolve => {
    const cancel = () => finish(denied)
    const finish = value => {
      calls.delete(id)
      signal?.removeEventListener('abort', cancel)
      clearTimeout(timer)
      resolve(value ?? denied)
    }
    const timer = setTimeout(cancel, native ? 600000 : 30000)
    calls.set(id, finish)
    signal?.addEventListener('abort', cancel, { once: true })
    send({id, method, params})
  })
}

const cancelled = {outcome: 'cancelled'}
const client = new AcpClient({
  runtime, workspaceRoot: process.cwd(), processScopeKey: 'news-' + process.pid,
  clientInfo: {name: 'news-' + channel, version: ACP_CLIENT_VERSION},
  requestTimeoutMs: 40000, promptIdleTimeoutMs: 600000, promptMaxDurationMs: 610000,
  hostCapabilities: { readTextFile: false, writeTextFile: false, terminal: false,
    elicitation: { form: false, url: false } },
  callbacks: {
    onLog(level, name) {
      if (name === 'transport.non_json_stdout_line' || name === 'transport.oversized_stdout_line') void shutdown(1)
    },
    onStatusChange(status) {
      if (connected && ['disconnected','error'].includes(status)) void shutdown(1)
    },
    onSessionEvent(event) {
      if (native && event.type === 'context_usage' && event.turnSpend && !event.isReplay) {
        turns.get(event.sessionId)?.addStep(event.turnSpend)
      }
    },
    onSessionUpdate(params) {
      if (!native && sessions.has(params.sessionId) && !params.isReplay &&
          params.update?.sessionUpdate !== 'agent_thought_chunk') {
        send({method:'session/update', params})
      }
    },
    async onPermissionRequest({params, signal, kind, nonAutoApprovable, securityWarning}) {
      if (native || !sessions.has(params.sessionId) || nonAutoApprovable || securityWarning ||
          (kind && kind !== 'permission')) return cancelled
      const reply = await ask('session/request_permission', params, signal, null)
      return reply?.outcome ?? cancelled
    },
    onNativeNotification({method, params}) {
      if (native && method === 'turn/completed') {
        const newsTurnSpend = turns.get(params.threadId)?.snapshot()
        turns.delete(params.threadId)
        send({method, params:{...params, newsTurnSpend}})
        return
      }
      if (native && ['turn/plan/updated','item/started','item/completed','item/agentMessage/delta'].includes(method)) send({method, params})
    },
    async onNativeRequest({method, params, signal}) {
      if (!native || method !== 'item/tool/call') return undefined
      return ask(method, params, signal, {success:false, contentItems:[]})
    }
  }
})

function unwrap(result) {
  if (!result.ok) throw result.error
  return result.value
}

async function route(method, params) {
  if (method === 'initialize' && !connected) {
    const {init} = unwrap(await client.connect())
    connected = true
    return {...init, newsSdk: ACP_CLIENT_VERSION}
  }
  if (!connected) throw Error()
  if (native) {
    // Preserve native dynamic tools, structured outputs, skill blocks and turn IDs.
    if (method === 'initialized') return
    if (!['thread/start','thread/resume','turn/start','turn/interrupt','model/list'].includes(method)) throw Error()
    if (method === 'turn/start') turns.set(params.threadId, createTurnSpendAccumulator(true))
    try {
      return unwrap(await client.requestAgent(method, params))
    } catch (error) {
      if (method === 'turn/start') turns.delete(params.threadId)
      throw error
    }
  }
  if (method === 'session/new' || method === 'session/load') {
    const restore = method === 'session/load'
    const handle = unwrap(await client.createSession({
      ...(restore ? {resumeSessionId:params.sessionId, restorePolicy:'restore-only'} : {}),
      suppressReplayUpdates:true, mcpServers:[]
    }))
    if (restore && handle.sessionId !== params.sessionId) throw Error()
    sessions.set(handle.sessionId, handle)
    return {sessionId:handle.sessionId, configOptions:handle.configOptions ?? []}
  }
  const handle = sessions.get(params.sessionId)
  if (!handle) throw Error()
  switch (method) {
    case 'session/set_config_option':
      return unwrap(await handle.setConfigOption(params.configId, params.value))
    case 'session/prompt': {
      const result = unwrap(await handle.prompt(params.prompt[0].text))
      return {...result, usage:{...result.usage, acpClientVersion:ACP_CLIENT_VERSION}}
    }
    case 'session/cancel': return unwrap(await handle.cancel())
    default: throw Error()
  }
}

async function receive(line) {
  let msg
  try {
    msg = JSON.parse(line)
    if (!msg.method) return calls.get(msg.id)?.(msg.result)
    const result = await route(msg.method, msg.params ?? {})
    if (msg.id != null) send({id:msg.id, result})
  } catch (error) {
    // Do not return provider bodies, credentials, tool arguments or command lines.
    const message = String(error?.message ?? '')
    if (closing || error?.code === 'ACP_NOT_CONNECTED' || /connection (closed|lost|changed)|process exited|transport closed/i.test(message)) {
      if (msg?.id != null) send({id:msg.id, error:{code:-32098, message:'transport closed'}})
      return shutdown(1)
    }
    const status = /quota exceeded|usage limit exceeded/i.test(message) ? 'quota exceeded'
      : /429|rate.limit/i.test(message) ? '429' : /401|unauthorized/i.test(message) ? '401' : 'ACP request failed'
    if (msg?.id != null) send({id:msg.id, error:{code:error?.rpcCode ?? -32603, message:status}})
    if (!msg || msg.method === 'initialize') await shutdown(1)
  }
}

async function shutdown(code) {
  if (closing) return
  closing = true
  for (const finish of calls.values()) finish(null)
  const timer = setTimeout(() => process.exit(1), 3500)
  try { await client.disconnect('host closed') } finally { clearTimeout(timer); process.exit(code) }
}

const lines = createInterface({input:process.stdin, crlfDelay:Infinity})
lines.on('line', line => void receive(line))
lines.on('close', () => void shutdown(0))
for (const signal of ['SIGTERM','SIGINT']) process.on(signal, () => void shutdown(0))
