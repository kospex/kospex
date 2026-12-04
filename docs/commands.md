# Commands

The main command is _kospex_ however there are some other helper commands as well.

## kospex

The main "do-er" of tasks.

See [kospex](kospex) for more details. For example, `kospex advisory-history -package
pypi:requests` shows which releases of a package have known advisories; see
[advisory-history](kospex#advisory-history).

## kgit

Git wrappers and useful git utilities.

See [kgit](kgit) for more details.

## kweb

A simple web interface to view the data in the kospex database.

Run the following command:

```bash
kweb
```

Point your browser to [http://127.0.0.1:8000](http://127.0.0.1:8000)

kweb asks for a passphrase before it shows anything; see [Web UI authentication](kweb/authentication).

## krunner

Run commands on all repos in a directory (usually the KOSPEX_CODE directory.)

See [krunner](krunner) for more details.
