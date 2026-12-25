"""Stand-ins for jest 30, mocha 12 and phpunit 12: the files, flags and results of the real ones, for runs without
a network. Each runs the project's test files in one process."""

RUN = r"""
const fs = require('fs'), path = require('path');
const found = (dir) => fs.readdirSync(dir, {withFileTypes: true}).flatMap((one) =>
  one.name === 'node_modules' || one.name.startsWith('.') ? [] : one.isDirectory() ? found(path.join(dir, one.name))
    : [path.join(dir, one.name)]);
"""

# jest: `--json --outputFile=F` writes the results; an unknown flag is refused; the end is printed as jest's is
JEST = RUN + r"""
const flags = process.argv.slice(2).filter((word) => word.startsWith('--'));
const words = process.argv.slice(2).filter((word) => !word.startsWith('--'));
if (flags.some((flag) => !/^--(json|outputFile=.*|ci)$/.test(flag))) { console.error('Unrecognized option'); process.exit(1); }
const out = (flags.find((flag) => flag.startsWith('--outputFile=')) || '').slice(13);
const files = found(process.cwd()).filter((file) => /\.test\.js$/.test(file))
  .filter((file) => !words.length || words.some((word) => file.includes(word)));
const results = files.map((name) => {
  const suite = {name, status: 'passed', message: '', assertionResults: []};
  global.test = global.it = (title, run) => {
    const one = {ancestorTitles: [], title, status: 'passed', failureMessages: []};
    suite.assertionResults.push(one);
    try { run(); } catch (error) { one.status = suite.status = 'failed'; one.failureMessages.push(String(error.stack)); }
  };
  try { require(name); } catch (error) { suite.status = 'failed'; suite.message = String(error.stack); suite.assertionResults = []; }
  return suite;
});
const all = results.flatMap((one) => one.assertionResults), red = all.filter((one) => one.status === 'failed');
const dead = results.filter((one) => one.status === 'failed' && !one.assertionResults.length);
for (const one of red) console.error(`  ● ${one.title}\n`);
for (const one of dead) console.error(`FAIL ${path.relative('.', one.name)}\n  ● Test suite failed to run\n`);
console.error(`Tests:       ${red.length ? red.length + ' failed, ' : ''}${all.length - red.length} passed, ${all.length} total`);
if (out) fs.writeFileSync(out, JSON.stringify({testResults: results}));
process.exit(red.length || dead.length ? 1 : 0);
"""

MOCHA_RUNNER = r"""
const {EventEmitter} = require('events');
class Runner extends EventEmitter {
  run(tests, done) {
    const red = [];
    this.suite = {bail: () => false};
    this.emit('start');
    for (const {file, title, body} of tests) {
      const test = {file, title, titlePath: () => [title]};
      try { body(); this.emit('pass', test); } catch (error) { red.push([title, error]); this.emit('fail', test, error); }
    }
    this.failures = red.length;
    this.emit('end');
    done(tests.length - red.length, red);
  }
}
module.exports = Runner;
"""

# mocha: test/ in one process; a file that does not load ends the run before its first test. Node says of a module
# that lacks an export only what it lacks, not who asked
MOCHA = RUN + r"""
const Runner = require('../lib/runner.js');
const {pathToFileURL} = require('url');
async function main() {
  const tests = [];
  for (const file of found(path.resolve('test')).sort()) {
    global.it = (title, body) => tests.push({file, title, body});
    try {
      if (file.endsWith('.mjs')) await import(pathToFileURL(file)); else require(file);
    } catch (error) {
      console.error('\n Exception during run:', file.endsWith('.mjs') ? `SyntaxError: ${error.message}` : error.stack);
      process.exit(1);
    }
  }
  new Runner().run(tests, (green, red) => {
    console.log(`\n\n  ${green} passing (4ms)${red.length ? `\n  ${red.length} failing\n` : ''}`);
    red.forEach(([title, error], at) => console.log(`  ${at + 1}) ${title}:\n     ${error.message}\n`));
    process.exit(red.length);
  });
}
main();
"""

NODE = {"node_modules/jest/bin/jest.js": JEST, "node_modules/mocha/bin/mocha.js": MOCHA,
        "node_modules/mocha/lib/runner.js": MOCHA_RUNNER}

# phpunit: `--log-junit F` writes the results, every tests/*Test.php holds one class of test methods
PHPUNIT = r"""<?php
$words = array_slice($_SERVER['argv'], 1);
$at = array_search('--log-junit', $words, true);
$log = $at === false ? null : $words[$at + 1];
[$rows, $red, $all] = ['', [], 0];
foreach (glob('tests/*Test.php') as $file) {
    require $file;
    $class = basename($file, '.php');
    foreach (preg_grep('/^test/', get_class_methods($class)) as $name) {
        $all++;
        $place = 'name="' . $name . '" file="' . realpath($file) . '" class="' . $class . '"';
        try {
            (new $class())->$name();
            $rows .= "<testcase $place/>";
        } catch (Throwable $error) {
            $red[] = "$class::$name";
            $rows .= "<testcase $place><failure>" . htmlspecialchars((string) $error) . '</failure></testcase>';
        }
    }
}
if ($log) {
    file_put_contents($log, "<?xml version=\"1.0\"?><testsuites><testsuite>$rows</testsuite></testsuites>");
}
foreach ($red as $number => $name) {
    echo $number + 1, ") $name\nwrong\n\n";
}
echo $red ? "FAILURES!\nTests: $all, Assertions: $all, Failures: " . count($red) . ".\n" : "OK ($all tests, $all assertions)\n";
exit($red ? 1 : 0);
"""
