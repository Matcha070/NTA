from typer.testing import CliRunner

from nta import __version__
from nta.cli import app

runner = CliRunner()


def test_help_shows_up():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "NTA" in result.output


def test_version():
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert __version__ in result.output
