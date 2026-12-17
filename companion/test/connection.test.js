// SPDX-License-Identifier: MIT
'use strict'

const assert = require('node:assert/strict')
const test = require('node:test')
const { setImmediate: nextTurn } = require('node:timers/promises')
const { InstanceStatus } = require('@companion-module/base')
const { KvmBridge } = require('../src/bridge')
const { TesmartKvm } = require('../src/connection')

const initial = { routing: { A: 1, B: 2, C: 3 }, focus: 2 }
const changed = { routing: { A: 4, B: 4, C: 4 }, focus: 4 }

function harness(t, respond) {
	const instance = Object.create(TesmartKvm.prototype)
	const record = { calls: [], statuses: [], feedbackChecks: 0, maxConcurrent: 0 }
	let active = 0
	t.mock.method(KvmBridge.prototype, 'request', async function (method, args = {}) {
		record.calls.push([this.config.port, method, args])
		record.maxConcurrent = Math.max(record.maxConcurrent, ++active)
		try { return await respond(this.config.port, method, args) }
		finally { active-- }
	})
	Object.assign(instance, {
		log() {}, setActionDefinitions() {}, setPresetDefinitions() {}, setVariableDefinitions() {},
		setVariableValues(values) { record.variables = values },
		setFeedbackDefinitions(definitions) { record.feedbacks = definitions },
		checkFeedbacks() { record.feedbackChecks++ },
		updateStatus(status) { record.statuses.push(status) },
	})
	t.after(() => instance.destroy())
	return { instance, record }
}

async function started(instance, port = 'auto') {
	await instance.init({ port })
	await instance.session.queue
	await nextTurn()  // Let the completed poll schedule its next timer.
}

function pollNow(instance) {
	const session = instance.session
	clearTimeout(session.timer)
	return instance.poll(session)
}

function deferred() {
	let resolve
	const promise = new Promise((r) => { resolve = r })
	return { promise, resolve }
}

test('poll recovers from a missing Python or USB adapter and refreshes status, variables and feedback', async (t) => {
	let phase = 'missing-python'
	const { instance, record } = harness(t, (_, method) => {
		if (phase === 'missing-python') throw Object.assign(new Error('Cannot start Python'), { code: 'bridge' })
		if (method === 'ports') return phase === 'online' ? [{ device: 'COM7', description: 'FTDI' }] : []
		if (phase === 'missing-usb') throw Object.assign(new Error('No USB adapter'), { code: 'offline' })
		return initial
	})
	await started(instance)
	assert.equal(record.statuses.at(-1), InstanceStatus.ConnectionFailure)
	assert.equal(record.variables.connection, 'Offline')
	await instance.performCommand(['focus', 'next'])

	phase = 'missing-usb'
	await pollNow(instance)
	assert.equal(record.statuses.at(-1), InstanceStatus.ConnectionFailure)
	assert.equal(record.variables.focus, '')
	assert.equal(record.feedbacks.online.callback({ options: {} }), false)
	const checks = record.feedbackChecks

	phase = 'online'
	instance.session.nextScan = 0
	await pollNow(instance)
	assert.equal(record.statuses.at(-1), InstanceStatus.Ok)
	assert.equal(record.variables.connection, 'Online')
	assert.equal(record.variables.output_b, 'PC2')
	assert.equal(record.variables.focus, 'PC2')
	assert.ok(record.feedbackChecks > checks)
	assert.equal(record.feedbacks.online.callback({ options: {} }), true)
	assert.equal(record.feedbacks.routed_to_pc.callback({ options: { output: 'B', value: '2' } }), true)
	assert.ok(instance.getConfigFields()[0].choices.some((choice) => choice.id === 'COM7'))
	assert.equal(record.calls.some(([, method]) => method === 'set'), false)
	phase = 'missing-usb'
	await pollNow(instance)
	assert.equal(record.variables.output_b, '')
	assert.equal(record.variables.focus, '')
	assert.equal(record.feedbacks.routed_to_pc.callback({ options: { output: 'B', value: '2' } }), false)
})

test('button writes and their readbacks wait for a running poll and stay in order', async (t) => {
	const entered = deferred()
	const release = deferred()
	let state = initial
	let block = false
	const { instance, record } = harness(t, async (_, method, args) => {
		if (method === 'ports') return []
		if (method === 'status' && block) {
			block = false
			entered.resolve()
			await release.promise
		}
		if (method === 'status') return state
		if (method === 'query') return { topic: args.topic, value: 'off' }
		if (args.command === 'switch') state = changed
		return { verified: 'Verified ' + args.command }
	})
	await started(instance)
	record.calls.length = 0
	block = true
	const poll = pollNow(instance)
	await entered.promise
	const switching = instance.performCommand(['switch', '4'])
	const audio = instance.performCommand(['audio-follow', 'off'])
	assert.equal(record.calls.length, 1)
	release.resolve()
	await Promise.all([poll, switching, audio])
	assert.equal(record.maxConcurrent, 1)
	assert.deepEqual(record.calls.map(([, method, args]) => [method, args]), [
		['status', {}], ['set', { command: 'switch', value: '4' }], ['status', {}],
		['set', { command: 'audio-follow', value: 'off' }], ['query', { topic: 'audio-follow' }],
	])
	assert.equal(record.variables.focus, 'PC4')
	assert.equal(record.variables.audio_follow, 'off')
})

test('a status refresh after a disconnect cannot revive an earlier Next button press', async (t) => {
	const entered = deferred()
	const release = deferred()
	let disconnect = false
	const { instance, record } = harness(t, async (_, method) => {
		if (method === 'ports') return []
		if (method === 'status' && disconnect) {
			disconnect = false
			entered.resolve()
			await release.promise
			throw Object.assign(new Error('USB disconnected'), { code: 'offline' })
		}
		if (method === 'status') return initial
		return { verified: 'Verified next' }
	})
	await started(instance)
	disconnect = true
	const polling = pollNow(instance)
	await entered.promise
	const refresh = instance.performCommand(['status'])
	const stalePress = instance.performCommand(['switch', 'next'])
	release.resolve()
	await Promise.all([polling, refresh, stalePress])
	assert.equal(instance.kvmOnline, true)
	assert.equal(record.calls.filter(([, method]) => method === 'set').length, 0)
	await instance.performCommand(['switch', 'next'])
	assert.equal(record.calls.filter(([, method]) => method === 'set').length, 1)
})

for (const ending of ['reconfigure', 'destroy']) {
	test('stale status and queued actions are discarded on ' + ending, async (t) => {
		const entered = deferred()
		const release = deferred()
		let block = false
		const { instance, record } = harness(t, async (port, method) => {
			if (method === 'ports') return []
			if (port === 'first' && block) {
				entered.resolve()
				await release.promise
			}
			return port === 'first' ? initial : changed
		})
		await started(instance, 'first')
		const previous = instance.session
		block = true
		const polling = pollNow(instance)
		await entered.promise
		const button = instance.performCommand(['switch', 'next'])
		if (ending === 'reconfigure') {
			await instance.configUpdated({ port: 'second' })
			await instance.session.queue
		} else {
			await instance.destroy()
		}
		assert.equal(previous.bridge.abort.signal.aborted, true)
		const checks = record.feedbackChecks
		release.resolve()
		await Promise.all([polling, button])
		assert.equal(record.calls.some(([, method]) => method === 'set'), false)
		assert.equal(record.feedbackChecks, checks)
		if (ending === 'reconfigure') assert.equal(record.variables.focus, 'PC4')
		else assert.equal(instance.session, null)
	})
}

test('destroy immediately after a configuration update cannot resurrect polling', async (t) => {
	const { instance, record } = harness(t, (_, method) => method === 'ports' ? [] : initial)
	await started(instance, 'first')
	record.calls.length = 0
	const update = instance.configUpdated({ port: 'second' })
	const second = instance.session
	await instance.destroy()
	await update
	await second.queue
	await nextTurn()
	assert.equal(instance.session, null)
	assert.equal(second.timer, null)
	assert.equal(second.bridge.abort.signal.aborted, true)
	assert.equal(record.calls.filter(([port]) => port === 'second').length, 0)
})

test('optional query timeout does not knock a live connection offline, and bad config sets BadConfig', async (t) => {
	const { instance, record } = harness(t, (_, method, args) => {
		if (method === 'ports') return []
		if (method === 'query' && args.topic === 'fan') {
			throw Object.assign(new Error('No reply to fan'), { code: 'offline' })
		}
		return initial
	})
	await started(instance)
	assert.equal(instance.kvmOnline, true)
	await instance.performCommand(['query', 'fan'])
	assert.equal(instance.kvmOnline, true)
	assert.equal(record.variables.focus, 'PC2')
	assert.equal(record.statuses.at(-1), InstanceStatus.Ok)

	await instance.configUpdated({ port: 'auto', python: '/bin/sh' })
	assert.equal(record.statuses.at(-1), InstanceStatus.BadConfig)
})

test('completion of an old in-flight write never queries or changes the replacement session', async (t) => {
	const entered = deferred()
	const release = deferred()
	const { instance, record } = harness(t, async (port, method) => {
		if (method === 'ports') return []
		if (method === 'set') {
			entered.resolve()
			await release.promise
			return { verified: 'Verified focus 1' }
		}
		return port === 'first' ? initial : changed
	})
	await started(instance, 'first')
	const writing = instance.performCommand(['focus', '1'])
	await entered.promise
	await instance.configUpdated({ port: 'second' })
	await instance.session.queue
	const calls = record.calls.length
	release.resolve()
	await writing
	assert.equal(record.calls.length, calls)
	assert.equal(record.variables.focus, 'PC4')
})
