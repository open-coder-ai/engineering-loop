'use strict';
// Loaded into every node of a checked command: jest, vitest and mocha say what they ran, whatever started them.
const fs = require('fs');

const report = process.env.LEAN_REPORT;
const say = (row) => fs.appendFileSync(report, JSON.stringify(row) + '\n');

/** The process that runs tests keeps the report to itself: a test that runs tests reports nothing. */
function claim(runner) {
  say({claim: runner});
  delete process.env.LEAN_REPORT;
}

const OWN = new RegExp('^--(json|outputFile|listTests|showConfig|init|version|help)\\b|^--watch(All)?(?!\\w|=false)|' +
  '^--reporter=(json|junit|blob)$|^-[hvw]$');

/** Add flags that write the results to a file of this process, when the command line has no such wish of its own. */
function flags(runner, more) {
  if (process.argv.slice(2).some((word) => OWN.test(word))) return;
  claim(runner);
  const end = process.argv.indexOf('--', 2);
  process.argv.splice(end < 0 ? process.argv.length : end, 0, ...more(`${report}.${process.pid}.json`));
}

/** Make mocha's runner write a row for each test it tells its own reporter of. */
function rows(Runner) {
  const emit = Runner.prototype.emit;
  const row = (test, status, error) => say({
    file: test.file || '', path: (test.titlePath ? test.titlePath() : [test.title]).slice(0, -1), name: test.title,
    status, err: error ? String(error.stack || error.message || error).slice(-3000) : ''});
  Runner.prototype.emit = function (event, test, error) {
    try {
      if (event === 'start') {
        delete process.env.LEAN_REPORT;
        say({start: 'mocha'});
      } else if (event === 'end') {
        if (this.failures && this.suite && this.suite.bail()) say({cut: 'mocha'});
        say({end: 'mocha'});
      } else if (event === 'pass' || event === 'fail' || event === 'pending') {
        row(test, event === 'pending' ? 'skip' : event, error);
      }
    } catch (_) { /* the project's own run goes on */ }
    return emit.apply(this, arguments);
  };
}

function start() {
  const {dirname, join} = require('path');
  const real = fs.realpathSync(process.argv[1]);
  const at = real.replace(/\\/g, '/');
  if (/\/(jest|jest-cli)\/bin\/jest\.js$|\/react-scripts\/scripts\/test\.js$/.test(at)) {
    flags('jest', (file) => ['--json', `--outputFile=${file}`]);
  } else if (/\/vitest\/(vitest\.mjs|dist\/cli(-wrapper)?\.js)$/.test(at) &&
      !['bench', 'list', 'init', 'watch', 'dev'].includes(process.argv[2])) {
    flags('vitest', (file) => ['--reporter=default', '--reporter=json', `--outputFile=${file}`]);
  } else if (/\/mocha\/(bin\/_?mocha(\.js)?|lib\/cli\/cli\.js)$/.test(at)) {
    const top = at.includes('/lib/cli/') ? join(dirname(real), '..', '..') : join(dirname(real), '..');
    const found = require(join(top, 'lib', 'runner.js'));
    rows(found.Runner || found.default || found);
    say({claim: 'mocha'});
  }
}

if (report && process.argv[1]) {
  try {
    if (require('worker_threads').isMainThread) start();
  } catch (_) { /* what cannot be told is read from what the runner prints */ }
}
