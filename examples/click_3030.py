import click
from click.testing import CliRunner


def test_an_option_without_a_value_is_none():
    @click.command()
    @click.option("--name")
    def greet(name):
        click.echo(repr(name))

    @click.command()
    @click.pass_context
    def main(context):
        context.invoke(greet)

    assert CliRunner().invoke(main).output == "None\n"
