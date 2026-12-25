import assert from 'node:assert/strict'
import test from 'node:test'
import { freshBoxes } from './fresh.ts'

const r = (type: 'box' | 'point', ...coords: number[]) => ({ id: 'a', label: '', type, coords })
test('keeps boxes that only touch a drawn region', () => assert.equal(freshBoxes([[10, 0, 20, 10]], [r('box', 0, 0, 11, 10)]).length, 1))
test('drops boxes already drawn', () => assert.equal(freshBoxes([[1, 1, 11, 11]], [r('box', 0, 0, 10, 10)]).length, 0))
test('drops boxes already marked with a point', () => assert.equal(freshBoxes([[0, 0, 10, 10]], [r('point', 5, 5)]).length, 0))
