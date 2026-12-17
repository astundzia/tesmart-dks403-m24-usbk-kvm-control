// SPDX-License-Identifier: MIT
'use strict'

const test = require('node:test')
const assert = require('node:assert/strict')
const { installControls, updateControls } = require('../src/controls')

function makeInstance() {
	const instance = {
		kvmOnline: false, currentState: {}, calls: [], feedbackChecks: 0,
		setActionDefinitions(defs) { this.actions = defs },
		setFeedbackDefinitions(defs) { this.feedbacks = defs },
		setVariableDefinitions(defs) { this.variableDefinitions = defs },
		setPresetDefinitions(defs) { this.presets = defs },
		setVariableValues(values) { this.values = { ...this.values, ...values } },
		checkFeedbacks() { this.feedbackChecks++ },
		async performCommand(argv) { this.calls.push(argv) },
	}
	installControls(instance)
	return instance
}

const pcs = ['1', '2', '3', '4']
const outputs = ['A', 'B', 'C']
const topics = ['audio', 'audio-follow', 'buzzer', 'compatibility', 'fan', 'focus', 'lighting',
	'mixed', 'mouse-switch', 'network', 'routing', 'scan', 'topology']

test('action menus issue each of the 53 supported control commands', async () => {
	const instance = makeInstance()
	const inputs = {
		switch: [...pcs, 'next'], focus: [...pcs, 'next'], audio: [...pcs, 'next'], route: pcs,
		'audio-follow': ['off', 'on'], buzzer: ['off', 'low', 'medium', 'high'],
		lighting: ['off', 'basic', 'flowing', 'breathing'], compatibility: ['off', 'on'],
		network: ['all', 'off', 'except-1', 'except-2', 'except-3', 'except-4'],
		'mouse-switch': ['off', 'on'], fan: ['off', 'auto', 'low', 'high'], scan: ['off', 'on'],
	}
	for (const [command, values] of Object.entries(inputs)) {
		const action = instance.actions[command.replace(/-/g, '_')]
		const valueField = action.options.find((field) => field.id === 'value')
		assert.deepEqual(valueField.choices.map((choice) => choice.id), values, command)
		if (command === 'route') {
			const outputField = action.options.find((field) => field.id === 'output')
			assert.deepEqual(outputField.choices.map((choice) => choice.id), outputs)
			for (const output of outputs) {
				for (const value of values) {
					await action.callback({ options: { output, value } })
					assert.deepEqual(instance.calls.at(-1), ['route', output, value])
				}
			}
		} else {
			for (const value of values) {
				await action.callback({ options: { value } })
				assert.deepEqual(instance.calls.at(-1), [command, value])
			}
		}
	}
	assert.equal(instance.calls.length, 53)
})

test('status and each query issue an exact read command', async () => {
	const instance = makeInstance()
	const query = instance.actions.query
	assert.deepEqual(query.options[0].choices.map((choice) => choice.id).sort(), topics)
	for (const topic of topics) {
		await query.callback({ options: { topic } })
		assert.deepEqual(instance.calls.at(-1), ['query', topic])
	}
	await instance.actions.status.callback({ options: {} })
	assert.deepEqual(instance.calls.at(-1), ['status'])
})

test('invalid saved options never reach the controller and command failures propagate', async () => {
	const instance = makeInstance()
	await assert.rejects(instance.actions.route.callback({ options: { output: 'D', value: '1' } }), /display/i)
	await assert.rejects(instance.actions.route.callback({ options: { output: 'A', value: 'next' } }), /value/i)
	await assert.rejects(instance.actions.query.callback({ options: { topic: 'constructor' } }), /setting/i)
	assert.deepEqual(instance.calls, [])
	instance.performCommand = async () => { throw new Error('KVM unplugged') }
	await assert.rejects(instance.actions.switch.callback({ options: { value: '2' } }), /KVM unplugged/)
})

test('topic and per-display variables reflect readbacks and clear on disconnect', () => {
	const instance = makeInstance()
	const ids = ['connection', 'output_a', 'output_b', 'output_c', ...topics.map((topic) => topic.replace(/-/g, '_'))]
	assert.deepEqual(instance.variableDefinitions.map((item) => item.variableId).sort(), ids.sort())
	assert.equal(instance.values.connection, 'Offline')
	instance.kvmOnline = true
	instance.currentState = { routing: 'A=PC4 B=PC1 C=PC3', focus: 'PC2', 'audio-follow': 'off' }
	updateControls(instance)
	assert.deepEqual([instance.values.output_a, instance.values.output_b, instance.values.output_c], ['PC4', 'PC1', 'PC3'])
	assert.equal(instance.values.connection, 'Online')
	assert.equal(instance.values.routing, instance.currentState.routing)
	assert.equal(instance.values.focus, 'PC2')
	assert.equal(instance.values.audio_follow, 'off')
	assert.equal(instance.values.fan, '')
	instance.kvmOnline = false
	updateControls(instance)
	for (const id of ids) assert.equal(instance.values[id], id === 'connection' ? 'Offline' : '', id)
	assert.equal(instance.feedbackChecks, 3)
})

test('feedbacks distinguish individual displays, focus, and a whole-KVM switch', () => {
	const instance = makeInstance()
	const active = (id, options = {}) => instance.feedbacks[id].callback({ options })
	instance.kvmOnline = true
	instance.currentState = { routing: 'A=PC3 B=PC1 C=PC3', focus: 'PC3' }
	assert.equal(active('online'), true)
	assert.equal(active('focused_pc', { value: '3' }), true)
	assert.equal(active('routed_to_pc', { output: 'B', value: '3' }), false)
	assert.equal(active('routed_to_pc', { output: 'B', value: '1' }), true)
	assert.equal(active('all_on_pc', { value: '3' }), false)
	instance.currentState.routing = 'A=PC3 B=PC3 C=PC3'
	assert.equal(active('all_on_pc', { value: '3' }), true)
	instance.currentState.focus = 'PC1'
	assert.equal(active('all_on_pc', { value: '3' }), false)
	instance.currentState.routing = 'A=PC3 B=PC3'
	assert.equal(active('routed_to_pc', { output: 'A', value: '3' }), false)
	instance.currentState = { routing: 'A=PC3 B=PC3 C=PC3', focus: 'PC3' }
	instance.kvmOnline = false
	for (const id of Object.keys(instance.feedbacks)) {
		assert.equal(active(id, { value: '3', output: 'B' }), false, id)
	}
})

test('all 20 presets invoke the intended action and highlight its matching readback', async () => {
	const instance = makeInstance()
	instance.kvmOnline = true
	assert.equal(Object.keys(instance.presets).length, 20)
	for (const value of pcs) {
		const focusPreset = instance.presets['focus_' + value]
		assert.equal(focusPreset.type, 'button')
		await instance.actions[focusPreset.steps[0].down[0].actionId].callback({ options: focusPreset.steps[0].down[0].options })
		assert.deepEqual(instance.calls.at(-1), ['focus', value])
		for (const output of [undefined, ...outputs]) {
			const id = output ? 'route_' + output.toLowerCase() + '_' + value : 'switch_' + value
			const preset = instance.presets[id]
			assert.equal(preset.type, 'button')
			const [{ actionId, options }] = preset.steps[0].down
			await instance.actions[actionId].callback({ options })
			assert.deepEqual(instance.calls.at(-1), output ? ['route', output, value] : ['switch', value])
			const [feedback] = preset.feedbacks
			assert.equal(feedback.feedbackId, output ? 'routed_to_pc' : 'all_on_pc')
			assert.deepEqual(feedback.options, options)
			instance.currentState = { routing: 'A=PC' + value + ' B=PC' + value + ' C=PC' + value, focus: 'PC' + value }
			assert.equal(instance.feedbacks[feedback.feedbackId].callback(feedback), true)
		}
	}
	// Numeric expression values from Companion should coerce cleanly.
	await instance.actions.route.callback({ options: { output: 'b', value: 3 } })
	assert.deepEqual(instance.calls.at(-1), ['route', 'B', '3'])
})
