/** Sentence splitting for report prose. Pure: no React, no DOM. */

interface TextSegmenter {
  segment(input: string): Iterable<{ segment: string }>
}

type SegmenterConstructor = new (
  locale: string,
  options: { granularity: 'sentence' },
) => TextSegmenter

const SegmenterClass = (Intl as unknown as { Segmenter?: SegmenterConstructor }).Segmenter

/** Tokens that end with a dot without ending the sentence. */
const ABBREVIATIONS = new Set([
  'e.g',
  'i.e',
  'etc',
  'vs',
  'cf',
  'approx',
  'no',
  'nos',
  'fig',
  'al',
])

const BOUNDARY = /[.!?][)"'”’]*\s+/g
const PRECEDING_TOKEN = /([A-Za-z][A-Za-z.]*)$/
const CODE_SPAN = /`[^`]+`/g
const MASK = /\uFFFC(\d+)\uFFFC/g
const CLAUSE = /; +/

/**
 * Split prose into sentences, then break each sentence at semicolon clause
 * boundaries so stored reports render stepwise. Every character is preserved
 * except the whitespace between sentences and around the split semicolons; each
 * result is trimmed.
 *
 * Inline code spans are masked first so punctuation inside them (`!=`, dots in
 * paths, semicolons) can never break a sentence or a clause. `Intl.Segmenter`
 * handles prose best but merges a sentence that opens with a code span, so its
 * segments are refined by the guarded regex splitter.
 */
export function splitSentences(text: string): string[] {
  const source = text.trim()
  if (!source) return []
  const spans: string[] = []
  const masked = source.replace(CODE_SPAN, (span) => {
    spans.push(span)
    return `\uFFFC${spans.length - 1}\uFFFC`
  })
  const segments = SegmenterClass
    ? splitWithSegmenter(SegmenterClass, masked)
    : [masked]
  return segments
    .flatMap((segment) => splitWithRegex(segment))
    .flatMap((part) => part.split(CLAUSE))
    .map((part) => part.replace(MASK, (_, index: string) => spans[Number(index)]))
    .map((part) => part.trim())
    .filter(Boolean)
}

function splitWithSegmenter(segmenter: SegmenterConstructor, source: string): string[] {
  const instance = new segmenter('en', { granularity: 'sentence' })
  return Array.from(instance.segment(source), (entry) => entry.segment)
}

/** Break after . ! ? only when the next chunk looks like a new sentence. */
function splitWithRegex(source: string): string[] {
  const parts: string[] = []
  let start = 0
  BOUNDARY.lastIndex = 0
  let match = BOUNDARY.exec(source)
  while (match) {
    const boundary = match.index + match[0].length
    const rest = source.slice(boundary)
    if (rest && !isAbbreviation(source, match.index) && /^[A-Z`"'“‘]/.test(rest)) {
      parts.push(source.slice(start, boundary))
      start = boundary
      BOUNDARY.lastIndex = boundary
    }
    match = BOUNDARY.exec(source)
  }
  parts.push(source.slice(start))
  return parts
}

/** `e.g.` / `i.e.` / `etc.` end with a dot but not a sentence. */
function isAbbreviation(source: string, dotIndex: number): boolean {
  const token = PRECEDING_TOKEN.exec(source.slice(0, dotIndex))
  if (!token) return false
  const word = token[1].toLowerCase()
  return ABBREVIATIONS.has(word) || word.length === 1
}
