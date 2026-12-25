import assert from 'node:assert/strict'
import test from 'node:test'
import { shiftLinks } from './links.ts'

const L = (start: number, end: number) => ({ start, end, region_ids: ['a'] })
const go = (a: string, b: string, l: ReturnType<typeof L>) => shiftLinks(a, b, [l]).map(x => b.slice(x.start, x.end))
test('insert before', () => assert.deepEqual(go('a cup here', 'see a cup here', L(0, 5)), ['a cup']))
test('insert after', () => assert.deepEqual(go('a cup here', 'a cup is here', L(0, 5)), ['a cup']))
test('edit inside', () => assert.deepEqual(go('a cup here', 'a red cup here', L(0, 5)), ['a red cup']))
test('phrase deleted', () => assert.deepEqual(go('a cup here', ' here', L(0, 5)), []))
test('edit across the edge', () => assert.deepEqual(go('a cup here', 'a cXXre', L(0, 5)), []))
