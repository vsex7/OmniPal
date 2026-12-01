pragma ComponentBehavior: Bound
import Quickshell
import Quickshell.Io

// Shared omni-profile CLI runner with ~/.local/bin PATH fallback.
Process {
  id: cliProc
  property var cliArgs: []
  property string pathEnv: (Quickshell.env("HOME") || "") + "/.local/bin:" + (Quickshell.env("PATH") || "/usr/local/bin:/usr/bin:/bin")
  readonly property string outputText: outCollector.text
  readonly property string errorText: errCollector.text

  signal finished(int exitCode, string stdoutText, string stderrText)

  running: false
  command: ["env", "PATH=" + cliProc.pathEnv, "omni-profile"].concat(cliProc.cliArgs || [])
  stdout: StdioCollector { id: outCollector; waitForEnd: true }
  stderr: StdioCollector { id: errCollector; waitForEnd: true }
  onExited: function(exitCode) {
    cliProc.finished(exitCode, outCollector.text, errCollector.text)
  }

  function invoke(args) {
    if (args !== undefined) cliProc.cliArgs = args
    cliProc.running = false
    cliProc.running = true
  }
}
