const LOCATION = /^(.+?):(\d+(?:[-,]\d+)*)$/

/**
 * `path/to/file.ext:12-20` as a Bitbucket source link at the reviewed commit.
 * `repo` is `workspace/repo`. Returns null for anything that is not path:lines.
 */
export function locationUrl(repo: string, commit: string, location: string): string | null {
  if (!repo || !commit) return null
  const match = LOCATION.exec(location)
  if (!match) return null
  const path = match[1].replace(/^\.?\//, '')
  const numbers = match[2].split(/[-,]/).map(Number).filter(Number.isFinite)
  if (numbers.length === 0) return null
  const first = Math.min(...numbers)
  const last = Math.max(...numbers)
  const lines = first === last ? `${first}` : `${first}:${last}`
  const encodedPath = path.split('/').map(encodeURIComponent).join('/')
  return `https://bitbucket.org/${repo}/src/${commit}/${encodedPath}#lines-${lines}`
}
