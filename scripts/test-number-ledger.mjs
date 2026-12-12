import { test } from 'node:test'
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'

const script = resolve(import.meta.dirname, '../.claude/skills/audit/scripts/audit-number-ledger.py')
const python = process.env.AWT_TEST_PYTHON || (process.platform === 'win32' ? 'python' : 'python3')

function check(prose, rows, { ext = 'md', artifact, name = 'source.txt', files } = {}) {
  const dir = mkdtempSync(join(tmpdir(), 'awt-numbers-'))
  try {
    mkdirSync(join(dir, 'sections'))
    writeFileSync(join(dir, 'sections', 'paper.' + ext), prose)
    const entries = rows.map(([n, value = n, locator = 'value=' + value, copies = 1, scope = '-']) =>
      [n, value, scope, name, locator, copies])
    writeFileSync(join(dir, name), artifact ?? entries.map(row => row[4]).join('\n'))
    const ledger = join(dir, 'ledger.tsv')
    writeFileSync(ledger, 'printed\tin_artifact\tscope\tartifact\tlocator\tcopies\n' + entries.map(row => row.join('\t')).join('\n'))
    const args = ['-X', 'utf8', script, '--base-dir', dir, '--ledger', ledger, '--json']
    if (files) args.push('--ledger-files', ledger + '=' + files)
    const r = spawnSync(python, args, { encoding: 'utf8', timeout: 30000 })
    assert.ok([0, 1].includes(r.status), String(r.error ?? r.stderr))
    const { findings, hard_finding_count: hard } = JSON.parse(r.stdout)
    assert.equal(r.status, hard ? 1 : 0)
    return findings.map(f => [f.kind, f.number])
  } finally {
    rmSync(dir, { recursive: true, force: true })
  }
}

test('a minus belongs to the number in both ledger binding and coverage', () => {
  for (const sign of ['-', '−']) {
    assert.deepEqual(check('The slope is ' + sign + '2.07.', [['2.07']]),
      [['number-not-in-manuscript', '2.07'], ['unledgered-number', '-2.07']])
    assert.deepEqual(check('Slope ' + sign + '2.07. Control +2.07.', [['-2.07'], ['2.07']]), [])
  }
  assert.deepEqual(check('The slope is +2.07.', [['-2.07']]),
    [['number-not-in-manuscript', '-2.07'], ['unledgered-number', '2.07']])
  assert.deepEqual(check('Slope $- 2.07$.', [['-2.07', '−2.07']], { ext: 'tex' }), [])
  assert.deepEqual(check('Slope -0.00000001.', [['-0.00000001', '0.00000001']]), [['printed-artifact-mismatch', '-0.00000001']])
})

test('directory scopes work with native paths and either slash convention', () => {
  for (const files of ['sections', 'sections/*.md', 'sections\\*.md']) {
    assert.deepEqual(check('Range 24 - 36.', [['24'], ['36']], { files }), [])
  }
})

test('ranges, exponents and grouped thousands have whole numeric boundaries', () => {
  assert.deepEqual(check('Range 24-36, interval -12–-10, p = 2e-12 in 4,207 cases.',
    [['24'], ['36'], ['-12'], ['-10'], ['2e-12'], ['4,207']]), [])
  assert.deepEqual(check('Total 4{,}207.', [['4,207', '4{,}207']], { ext: 'tex' }), [])
  assert.deepEqual(check('Total 4,207.', [['207']]), [['number-not-in-manuscript', '207'], ['unledgered-number', '4,207']])
})

test('Markdown percentages preserve subsequent prose, headings separate copies and scopes', () => {
  const text = '# Experiment 99\r\nPooled **75%** of _80_ samples\r\n## Check\r\nCount was 80.'
  assert.deepEqual(check(text, [['75', '0.75'], ['80', '80', 'n=80', 2]]), [])
  assert.deepEqual(check(text, [['75'], ['80', '80', 'n=80', 2, 'pooled']]), [['scope-missing', '80']])
  assert.deepEqual(check('- 2.07 per case\n- 2.07 per control', [['2.07', '2.07', 'value=2.07', 2]]), [])
  assert.deepEqual(check('Rate 75\\% of 80 samples. % 123 observations\n\\section{99}\nCount was 80.',
    [['75'], ['80', '80', 'n=80', 2]], { ext: 'tex' }), [])
})

test('numeric bounds apply both to the value in a locator and to the locator in the artifact', () => {
  for (const wrong of ['200', '120', '20.1', '-20', '20e3']) {
    assert.deepEqual(check('Count 20.', [['20', '20', 'n=' + wrong]]), [['value-not-in-locator', '20']])
    assert.deepEqual(check('Count 20.', [['20', '20', '20']], { artifact: 'n=' + wrong }), [['locator-not-in-artifact', '20']])
  }
  assert.deepEqual(check('Count 20.', [['20', '20', 'k1,20']], { name: 'table.csv', artifact: 'k1,20,340' }), [])
  assert.deepEqual(check('Effect 0.62.', [['0.62', '0.62', 'row,0.62']], { name: 'table.csv', artifact: 'row,0.621' }), [['locator-not-in-artifact', '0.62']])
})
