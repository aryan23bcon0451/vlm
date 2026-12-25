import type { Annotation, SeedClass, Text } from './api'

export const plural = (name: string) => (name.endsWith('seed') ? name + 's' : name)
const howMany = (name: string) => `How many ${plural(name)} are there?`

/**
 * Rebuilds the texts that follow directly from the classes: one description and one count per class present,
 * plus up to two absent classes. Texts written by hand are left alone. `offset` varies the absent classes between images.
 */
export function withStandardTexts(doc: Annotation, classes: SeedClass[], uid: () => string, offset: number): Annotation {
  const own = new Set(classes.flatMap(c => [plural(c.name), howMany(c.name)]))
  const texts: Text[] = doc.texts.filter(t => !own.has(t.text))
  const add = (kind: Text['kind'], text: string, region_ids: string[] = [], answer = '') => texts.push({ id: uid(), kind, text, answer, region_ids, links: [] })
  const absent: string[] = []
  for (const { name } of classes) {
    const ids = doc.regions.filter(r => r.label === name).map(r => r.id)
    if (!ids.length) { absent.push(name); continue }
    add('referring', plural(name), ids)
    if (name.endsWith('seed')) add('qa', howMany(name), ids, String(ids.length))
  }
  for (let i = 0; i < Math.min(2, absent.length); i++) add('negative', plural(absent[(offset + i) % absent.length]))
  return { ...doc, texts }
}
