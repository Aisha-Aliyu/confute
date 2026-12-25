from pydantic_settings import BaseSettings, CliApp


def test_a_set_from_the_command_line():
    class Settings(BaseSettings):
        ports: set[int] = set()

    settings = CliApp.run(Settings, cli_args=["--ports", "80", "--ports", "443"])
    assert settings.ports == {80, 443}
