# Loaded into every ruby of a checked command: minitest and rspec say what they ran, whatever started them.
if ENV["LEAN_REPORT"]
  module LeanReport
    FILE = ENV["LEAN_REPORT"]

    def self.say(row)
      require "json"
      File.open(FILE, "a") { |out| out.write(JSON.generate(row) + "\n") }
    rescue StandardError
      nil # the project's own run goes on
    end

    # The process that runs tests keeps the report to itself: a test that runs tests reports nothing.
    def self.start(runner)
      ENV.delete("LEAN_REPORT")
      say(start: runner)
    end

    def self.text(error)
      said = [error.class, error.message, *Array(error.backtrace).first(20)].join("\n").scrub
      said[-3000, 3000] || said
    end

    # A block's title as its file has it: `test "one word"` runs as test_one_word, `it "x"` as test_0001_x.
    def self.title(name, file, line)
      said = File.readlines(file)[line - 1].to_s[/^\s*(?:test|it|specify)[\s(]+(["'])(.*?)\1/, 2] if file && line
      plain = ->(words) { words.tr("^A-Za-z0-9", "") }
      said && plain[name].end_with?(plain[said]) ? said : name
    rescue StandardError
      name
    end

    module Mini
      def start
        LeanReport.start("minitest")
        super
      end

      def record(result)
        old = !result.respond_to?(:klass)
        file, line = old ? result.method(result.name).source_location : result.source_location
        status = result.skipped? ? "skip" : result.passed? ? "pass" : "fail"
        LeanReport.say(file: file ? File.expand_path(file) : "",
                       path: (old ? result.class.name : result.klass).to_s.split("::"),
                       name: LeanReport.title(result.name, file, line), status: status,
                       err: status == "fail" ? LeanReport.text(result.failure) : "")
        super
      end

      def report
        LeanReport.say(end: "minitest")
        super
      end
    end

    module Spec
      def start(*)
        LeanReport.start("rspec")
        super
      end

      def finish(*)
        LeanReport.say(cut: "rspec") if fail_fast_limit_met?
        LeanReport.say(end: "rspec")
        super
      end

      def example_passed(example)
        LeanReport.example(example, "pass")
        super
      end

      def example_failed(example)
        LeanReport.example(example, "fail")
        super
      end

      def example_pending(example)
        LeanReport.example(example, "skip")
        super
      end

      def notify_non_example_exception(exception, context)
        found = context.to_s[/while loading (.+?\.rb)/, 1]
        LeanReport.say(load: File.expand_path(found), err: LeanReport.text(exception)) if found
        super
      end
    end

    def self.example(example, status)
      error = example.execution_result.exception
      groups = example.example_group.parent_groups.reverse.map(&:description)
      say(file: File.expand_path(example.file_path), path: groups, name: example.description, status: status,
          err: error && status == "fail" ? text(error) : "")
    end

    HOOKS = {
      "Minitest" => lambda do
        return unless defined?(Minitest::CompositeReporter)

        say(claim: "minitest")
        Minitest::CompositeReporter.prepend(Mini)
      end,
      "RSpec::Core::Reporter" => lambda do
        say(claim: "rspec")
        RSpec::Core::Reporter.prepend(Spec)
      end
    }.freeze
  end

  LEAN_SEEN = TracePoint.new(:end) do |found|
    begin # an older ruby knows no rescue in a block
      hook = found.self.is_a?(Module) && LeanReport::HOOKS[Module.instance_method(:name).bind(found.self).call]
      LEAN_SEEN.disable if hook && hook.call
    rescue StandardError
      nil
    end
  end
  LEAN_SEEN.enable
end
