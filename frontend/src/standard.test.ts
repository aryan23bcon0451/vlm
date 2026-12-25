import assert from 'node:assert/strict'
import test from 'node:test'
import { withStandardTexts } from './standard.ts'

const classes = ['healthy seed', 'broken seed', 'weed seed', 'inert matter'].map(name => ({ name, group: 'defect' as const }))
const region = (id: string, label: string) => ({ id, label, type: 'box' as const, coords: [0, 0, 9, 9] })
let n = 0
const uid = () => String(n++)

test('describes, counts and adds absent classes', () => {
  const d = withStandardTexts({ regions: [region('a', 'broken seed'), region('b', 'broken seed'), region('c', 'inert matter')], texts: [] }, classes, uid, 0)
  assert.deepEqual(d.texts.map(t => [t.kind, t.text, t.answer, t.region_ids.join()]), [
    ['referring', 'broken seeds', '', 'a,b'], ['qa', 'How many broken seeds are there?', '2', 'a,b'], ['referring', 'inert matter', '', 'c'],
    ['negative', 'healthy seeds', '', ''], ['negative', 'weed seeds', '', '']])
})
test('running again replaces its own texts and keeps handwritten ones', () => {
  const hand = { id: 'h', kind: 'referring' as const, text: 'the seed at the top', answer: '', region_ids: ['a'], links: [] }
  const once = withStandardTexts({ regions: [region('a', 'broken seed')], texts: [hand] }, classes, uid, 1)
  const twice = withStandardTexts({ ...once, regions: [region('a', 'healthy seed')] }, classes, uid, 1)
  assert.equal(twice.texts[0], hand)
  assert.equal(new Set(twice.texts.map(t => t.text)).size, twice.texts.length)
  assert.ok(!twice.texts.some(t => t.kind === 'referring' && t.text === 'broken seeds'))
})
