const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const fs = require('node:fs');
const {test} = require('node:test');
const vm = require('node:vm');

const app = fs.readFileSync('web/dist/app.js', 'utf8');
const data = JSON.parse(fs.readFileSync('web/dist/data/replay.json', 'utf8'));
const receipt = vm.runInNewContext(app.slice(0, app.indexOf("fetch('data/replay.json'")) + '\nreplayReceipt');
test('all browser downloads match independent CLI records with and without hindsight', () => {
  const python = `import json
from cascade.replay import load_replay, receipt
d = load_replay()
print(json.dumps([receipt(d, day["date"], f["cutoff"][11:16], "DEN", outcomes=outcome)
  for day in d["days"] for f in day["frames"] for outcome in (False, True)]))`;
  const expected = JSON.parse(execFileSync('python3', ['-S', '-c', python], {encoding:'utf8'}));
  const actual = data.days.flatMap(day => day.frames.flatMap(frame =>
    [false,true].map(show => receipt(data,frame,'DEN',show))));
  assert.equal(actual.length,192);
  assert.deepEqual(JSON.parse(JSON.stringify(actual)), expected);
});
test('invalid data cannot shrink the reported denominator', () => {
  for (const patch of [{prediction: null}, {target_rate: 0.12457}, {scheduled: false},
      {airport: 'DEN'}, {max_event_available_at: '2024-01-01'}, {label_available_at: '2023-01-01'}]) {
    const frame = structuredClone(data.days[0].frames[16]);
    Object.assign(frame.airports[0], patch);
    assert.throws(() => receipt(data,frame,'DEN',true));
  }
});
