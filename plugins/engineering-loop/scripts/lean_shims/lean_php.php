<?php
// Runs before every php script of a checked command: phpunit writes its results to a file, whatever started it.
(static function (): void {
    $report = getenv('LEAN_REPORT');
    $words = $_SERVER['argv'] ?? [];
    if (!$report || PHP_SAPI !== 'cli' || !$words) {
        return;
    }
    if (!in_array(basename($words[0]), ['phpunit', 'phpunit.phar', 'pest', 'paratest', 'simple-phpunit'], true)
        || preg_grep('/^--(log-junit|list-|version|help|generate-)/', $words)) {
        return;
    }
    file_put_contents($report, json_encode(['claim' => 'phpunit']) . "\n", FILE_APPEND);
    putenv('LEAN_REPORT');
    unset($_SERVER['LEAN_REPORT'], $_ENV['LEAN_REPORT']);
    array_splice($words, 1, 0, ['--log-junit', $report . '.' . getmypid() . '.xml']);
    $_SERVER['argv'] = $GLOBALS['argv'] = $words;
    $_SERVER['argc'] = $GLOBALS['argc'] = count($words);
})();
