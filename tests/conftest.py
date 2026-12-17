import pytest


def pytest_addoption(parser):
    parser.addoption("--fail-on-skip", action="store_true", help="Fail if any tests are skipped.")


def pytest_sessionfinish(session, exitstatus):
    if exitstatus != pytest.ExitCode.OK or not session.config.getoption("--fail-on-skip"):
        return
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    if reporter.stats.get("skipped"):
        reporter.ensure_newline()
        reporter.write_line("--fail-on-skip: skipped tests are not allowed.", red=True)
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
