""" Helper functions for kospex """
import os
import re
import subprocess
import shlex
import base64
import csv
import time
import functools
import logging
from datetime import datetime, timezone, timedelta
from dateutil import parser
from collections import Counter, OrderedDict
from prettytable import PrettyTable
from rich.console import Console as RichConsole
from rich.measure import Measurement as RichMeasurement
from rich.table import Table as RichTable


# Import centralized logging after other imports to handle potential import errors
try:
    from .kospex_logging import get_logger, validate_logging_setup
except ImportError:
    # Try absolute import as fallback
    try:
        from kospex_logging import get_logger, validate_logging_setup
    except ImportError:
        # Final fallback if kospex_logging is not available
        get_logger = None
        validate_logging_setup = None

KOSPEX_DB_FILENAME="kospex.db"

KOSPEX_DEFAULT_ENV = """
#KOSPEX_CODE=ENTER_YOUR_CODE_DIRECTORY

# Look dependencies up on deps.dev and PyPI during kospex sca / krunner osi.
# false = parse and save only, nothing is sent (override with -enrich).
#KOSPEX_DEPS_ENRICH=true

# Package name prefixes that are never looked up, even with -enrich
# (ecosystem:prefix, comma-separated; maven covers Gradle; GOPRIVATE is also read).
#KOSPEX_DEPS_PRIVATE=maven:com.example,go:github.com/example
"""

# The path settings HabitatConfig resolves, in the order they are reported.
# (setting, HabitatConfig attribute)
KOSPEX_CONFIG_PATHS = (
    ("KOSPEX_HOME", "home"),
    ("KOSPEX_CONFIG", "config_file"),
    ("KOSPEX_DB", "db_path"),
    ("KOSPEX_CODE", "code_dir"),
    ("KOSPEX_LOGS", "logs_dir"),
)

KOSPEX_CONFIG_ITEMS = [name for name, _ in KOSPEX_CONFIG_PATHS]

DEFAULT_STATUS_THRESHOLDS = OrderedDict({
    "Single day": 1,
    "< 3 months": 90,
    "< 6 months": 180,
    "< 1 year": 365,
    "< 2 years": 730,
    #"5+ years": 1825
})

DEFAULT_MAX_STATUS = "2+ Years"

def is_git(directory):
    """Simple directory check to see if it's a git repo"""
    git_path = f"{directory}/.git/"
    return os.path.exists(git_path)

def init(create_directories=True, setup_logging=True, verbose=False):
    """
    Initialize the kospex environment with enhanced directory and logging setup.

    Paths are resolved by HabitatConfig, which applies one order to every
    setting: environment, then kospex.env, then the default (see
    docs/configuration.md). init() does not write path variables into
    os.environ: an exported value sits at the top of that order, so writing
    KOSPEX_DB / KOSPEX_CONFIG here used to override the user's own settings.

    What it still does:
      - loads kospex.env into the environment without replacing a variable
        that is already set, for the settings HabitatConfig does not own
        (GITHUB_TOKEN, REQUESTS_CA_BUNDLE, ...), and expands `~` in the CA
        bundle variables;
      - creates KOSPEX_HOME (with a default kospex.env) and the logs directory,
        and kospex.auth.env if it is missing;
      - checks KOSPEX_CODE exists and validates logging.

    Args:
        create_directories: Whether to create directories if they don't exist
        setup_logging: Whether to initialize the centralized logging system
        verbose: Whether to print detailed status information

    Returns:
        dict: Initialization status and validation results
    """
    from kospex.habitat_config import HabitatConfig
    config = HabitatConfig.get_instance()

    kospex_home = config.home

    # Initialize status tracking. environment_vars_set lists the variables
    # loaded from kospex.env into the environment.
    init_status = {
        "kospex_home": str(kospex_home),
        "directories_created": [],
        "environment_vars_set": [],
        "logging_status": None,
        "warnings": [],
        "errors": []
    }

    try:
        if create_directories and not kospex_home.exists():
            kospex_home.mkdir(mode=0o750, parents=True, exist_ok=True)
            init_status["directories_created"].append(str(kospex_home))
            if verbose:
                print(f"✓ Created KOSPEX_HOME: {kospex_home}")

            # A fresh home gets a commented-out kospex.env. Only when the home
            # was just made: a missing KOSPEX_CONFIG path is not created.
            config_file = config.config_file
            if config_file.parent == kospex_home and not config_file.exists():
                config_file.write_text(KOSPEX_DEFAULT_ENV)
                init_status["directories_created"].append(str(config_file))
                if verbose:
                    print(f"✓ Created environment file: {config_file}")

        # kweb's secrets file, all comments. Checked on every run that creates
        # directories, so an existing home gets one too.
        if create_directories and kospex_home.is_dir():
            from kospex.web_auth import ensure_auth_file
            auth_file = config.auth_file
            try:
                if ensure_auth_file(auth_file):
                    init_status["directories_created"].append(str(auth_file))
                    if verbose:
                        print(f"✓ Created authentication file: {auth_file}")
            except OSError as e:
                warning_msg = f"Could not create {auth_file}: {e}"
                init_status["warnings"].append(warning_msg)
                if verbose:
                    print(f"⚠ WARNING: {warning_msg}")

        # Load existing configuration
        config_path = config.config_file
        if config_path.exists():
            loaded, ignored = load_config(str(config_path))
            init_status["environment_vars_set"].extend(loaded)
            for var in ignored:
                init_status["warnings"].append(
                    f"{var} in {config_path} is ignored: it locates kospex.env, "
                    f"so set it in the environment instead"
                )

        # Validate code directory exists
        kospex_code = config.code_dir
        if not kospex_code.is_dir():
            warning_msg = f"KOSPEX_CODE directory '{kospex_code}' does not exist"
            init_status["warnings"].append(warning_msg)
            if verbose:
                print(f"⚠ WARNING: {warning_msg}")

        # Create logs directory (will be handled by centralized logging, but maintain compatibility)
        kospex_logs = config.logs_dir
        if create_directories and not kospex_logs.exists():
            kospex_logs.mkdir(mode=0o750, parents=True, exist_ok=True)
            init_status["directories_created"].append(str(kospex_logs))
            if verbose:
                print(f"✓ Created logs directory: {kospex_logs}")

        # Initialize centralized logging system if available and requested
        if setup_logging and get_logger and validate_logging_setup:
            try:
                # Validate logging setup
                logging_status = validate_logging_setup()
                init_status["logging_status"] = logging_status

                if verbose:
                    if logging_status.get("directories_exist") and logging_status.get("directories_writable"):
                        print("✓ Logging system validated successfully")
                    else:
                        print("⚠ Logging system validation found issues")
                        for error in logging_status.get("errors", []):
                            print(f"  - {error}")
            except Exception as e:
                error_msg = f"Failed to initialize centralized logging: {e}"
                init_status["errors"].append(error_msg)
                if verbose:
                    print(f"⚠ WARNING: {error_msg}")
                    print("  Continuing with legacy logging setup")

        if verbose and not init_status["errors"]:
            print("\n✓ Kospex initialization complete!")

    except Exception as e:
        error_msg = f"Critical error during initialization: {e}"
        init_status["errors"].append(error_msg)
        if verbose:
            print(f"✗ ERROR: {error_msg}")

    return init_status


def get_kospex_logger(module_name='kospex'):
    """
    Get a logger instance for Kospex modules with fallback support.

    Args:
        module_name: Name of the module requesting the logger

    Returns:
        Logger instance (either from centralized system or basic logger)
    """
    if get_logger:
        try:
            return get_logger(module_name)
        except Exception as e:
            # Fallback to basic logging if centralized system fails
            logger = logging.getLogger(module_name)
            if not logger.handlers:
                handler = logging.StreamHandler()
                formatter = logging.Formatter('%(levelname)s: %(message)s')
                handler.setFormatter(formatter)
                logger.addHandler(handler)
                logger.setLevel(logging.INFO)
            logger.warning(f"Using fallback logging due to error: {e}")
            return logger
    else:
        # Basic logger when centralized logging is not available
        logger = logging.getLogger(module_name)
        if not logger.handlers:
            handler = logging.StreamHandler()
            formatter = logging.Formatter('%(levelname)s: %(message)s')
            handler.setFormatter(formatter)
            logger.addHandler(handler)
            logger.setLevel(logging.INFO)
        return logger


def validate_kospex_setup():
    """
    Comprehensive validation of Kospex environment setup.

    Returns:
        dict: Detailed validation results
    """
    validation = {
        "environment_vars": {},
        "directories": {},
        "logging": None,
        "database": None,
        "overall_status": "unknown",
        "recommendations": [],
        "critical_issues": []
    }

    # Path settings: the value kospex uses, and where it came from
    # (environment, kospex.env or default). "set" means not the default.
    from kospex.habitat_config import HabitatConfig
    config = HabitatConfig.get_instance()
    for var, attr in KOSPEX_CONFIG_PATHS:
        source = config.source(var)
        validation["environment_vars"][var] = {
            "set": source != "default",
            "value": str(getattr(config, attr)),
            "source": source,
        }

    # Check critical directories
    kospex_home = str(config.home)
    kospex_code = str(config.code_dir)

    validation["directories"]["kospex_home"] = {
        "path": kospex_home,
        "exists": os.path.exists(kospex_home),
        "writable": os.access(kospex_home, os.W_OK) if os.path.exists(kospex_home) else False
    }

    validation["directories"]["kospex_code"] = {
        "path": kospex_code,
        "exists": os.path.exists(kospex_code),
        "readable": os.access(kospex_code, os.R_OK) if os.path.exists(kospex_code) else False
    }

    # Check logging system if available
    if validate_logging_setup:
        try:
            validation["logging"] = validate_logging_setup()
        except Exception as e:
            validation["logging"] = {"error": str(e)}

    # DB health. Imported here, not at module level: kospex_schema imports this
    # module, and kospex/db/* imports kospex_schema.
    try:
        from kospex.db.health import db_status
        validation["database"] = db_status()
    except Exception as e:
        validation["database"] = {"error": str(e), "pending_count": 0}

    # Generate recommendations
    if not validation["directories"]["kospex_home"]["exists"]:
        validation["recommendations"].append("Run 'kospex init --create' to initialize directory structure")

    if not validation["directories"]["kospex_code"]["exists"]:
        validation["recommendations"].append(f"Create code directory: mkdir -p {kospex_code}")

    if validation["database"] and validation["database"].get("pending_count"):
        validation["recommendations"].append(
            "Run 'kospex upgrade-db -apply' to apply pending database migrations"
        )

    # Determine overall status
    critical_issues = []
    if not validation["directories"]["kospex_home"]["exists"]:
        critical_issues.append("KOSPEX_HOME missing")
    if not validation["directories"]["kospex_home"]["writable"]:
        critical_issues.append("KOSPEX_HOME not writable")

    # A behind DB is not a healthy setup: kgit pull and deps -save fail on it.
    database = validation["database"] or {}
    if database.get("pending_count"):
        critical_issues.append(
            f"Database {database['pending_count']} migration(s) behind"
        )
    if database.get("exists") and not database.get("writable"):
        critical_issues.append("Database not writable")

    if not critical_issues:
        validation["overall_status"] = "healthy"
    else:
        validation["overall_status"] = "issues_found"
    validation["critical_issues"] = critical_issues

    return validation


class KospexTimer:
    """Simple context manager for timing operations."""

    def __init__(self, description="operation"):
        self.description = description
        self.elapsed = None

    def __enter__(self):
        self.start = time.time()
        return self

    def __exit__(self, *args):
        self.elapsed = time.time() - self.start

    def __str__(self):
        return f"{self.description}: {self.elapsed:.3f}s" if self.elapsed else self.description


def get_all_config():
    """The path settings kospex is using, as resolved by HabitatConfig."""
    from kospex.habitat_config import HabitatConfig
    config = HabitatConfig.get_instance()
    return {var: f"{getattr(config, attr)} ({config.source(var)})"
            for var, attr in KOSPEX_CONFIG_PATHS}

def get_kospex_config():
    """ Get the kospex config file path.

    Returns:
        str: Path to the kospex.env configuration file.
    """
    from kospex.habitat_config import HabitatConfig
    return str(HabitatConfig.get_instance().config_file)

def get_kospex_code_path():
    """ Get the kospex code directory.

    Returns:
        str: Path to the KOSPEX_CODE directory for git repositories.
    """
    from kospex.habitat_config import HabitatConfig
    return str(HabitatConfig.get_instance().code_dir)

def get_kospex_db_path():
    """ Get the kospex database path.

    Returns:
        str: Path to the kospex SQLite database file.

    Note:
        This function now delegates to HabitatConfig for path resolution.
        Directory creation is handled by HabitatConfig.ensure_directories().
    """
    from kospex.habitat_config import HabitatConfig
    config = HabitatConfig.get_instance()

    # Ensure home directory exists for backward compatibility
    if not config.home.exists():
        config.home.mkdir(parents=True, exist_ok=True)

    return str(config.db_path)

# kospex.env cannot set these: they say where kospex.env is.
CONFIG_FILE_LOCATORS = ("KOSPEX_HOME", "KOSPEX_CONFIG")


def load_config(config_file):
    """Load kospex.env into the environment, below anything already set.

    A variable already in the environment keeps its value (the environment
    outranks kospex.env). Path settings (KOSPEX_DB, KOSPEX_CODE, ...) are not
    copied: HabitatConfig reads them from the file itself. KOSPEX_HOME and
    KOSPEX_CONFIG are reported as ignored, since they locate this file.

    Returns:
        (loaded, ignored): the variable names set from the file, and the
        locator variables the file tried to set.
    """
    from kospex.habitat_config import HabitatConfig, read_env_file
    loaded, ignored = [], []
    for key, value in read_env_file(config_file).items():
        if key in CONFIG_FILE_LOCATORS:
            ignored.append(key)
        elif key in HabitatConfig.PATH_SETTINGS:
            continue
        elif key not in os.environ:
            os.environ[key] = value
            loaded.append(key)
    expand_ca_bundle_paths()
    return loaded, ignored


# The variables requests reads for its CA bundle, in its order: the first
# non-empty one wins (requests.utils / Session.merge_environment_settings).
from kospex.ca_bundles import BUNDLE_VARS as CA_BUNDLE_VARS  # noqa: E402


def expand_ca_bundle_paths():
    """Expand a leading `~` in REQUESTS_CA_BUNDLE / CURL_CA_BUNDLE (#453).

    A shell expands `~` before kospex sees it, but kospex.env is read by
    python-dotenv, which does not, and requests opens the path as given.
    `REQUESTS_CA_BUNDLE=~/certs/ca.pem` in kospex.env then failed every
    lookup with "Could not find a suitable TLS CA certificate bundle".
    """
    for var in CA_BUNDLE_VARS:
        value = os.environ.get(var)
        if value and value.startswith("~"):
            os.environ[var] = os.path.expanduser(value)


def ca_bundle_problem():
    """A message if the CA bundle requests will use does not exist, else None.

    requests checks the path only when it connects, and raises a plain
    OSError, not a RequestException: a lookup loop does not catch it, so a
    bad path ended `sca` and `krunner osi` with a traceback. Commands that
    look packages up call this first and stop with the message instead.
    """
    var = next((v for v in CA_BUNDLE_VARS if os.environ.get(v)), None)
    if var is None:
        return None
    path = os.environ[var]
    if os.path.exists(path):
        return None
    return (f"{var} is set to {path}, which does not exist, so no HTTPS lookups "
            f"can be made. Set it to the full path of a CA bundle file, or unset it "
            f"to use requests' own bundle (certifi). It is read from the environment "
            f"or ~/kospex/kospex.env.")


SSL_CA_BUNDLE_ADVICE = (
    "Python's requests library does not use the system or OS certificate store, "
    "or SSL_CERT_FILE; it uses its own CA bundle (certifi). If you are behind a "
    "TLS-intercepting proxy, point it at a CA bundle that includes your "
    "organisation's CA, e.g.:\n"
    "  export REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt   # Debian/Ubuntu\n"
    "  export REQUESTS_CA_BUNDLE=/etc/pki/tls/certs/ca-bundle.crt     # RHEL/Fedora\n"
    "or set it in ~/kospex/kospex.env. `kospex connectivity` tests the connection. "
    "See https://docs.kospex.io/troubleshooting"
)


def url_failure_summary(failures):
    """Lines explaining failed external requests, or [] when there were none.

    `failures` is KospexQuery.url_failures: {exception class name: (count,
    first exception)}. An SSL failure gets the CA bundle advice, since that
    is the usual cause and the fix is on the user's side.
    """
    if not failures:
        return []
    total = sum(count for count, _ in failures.values())
    kinds = ", ".join(f"{name} x{count}" for name, (count, _) in sorted(failures.items()))
    lines = [f"{total} request{'' if total == 1 else 's'} to external services failed "
             f"with no response ({kinds}). Those lookups are recorded as lookup_error, "
             "not as missing packages."]
    ssl_error = next((e for name, (_, e) in failures.items() if "SSL" in name), None)
    if ssl_error is not None:
        lines.append(f"SSL error: {ssl_error}")
        lines.append(SSL_CA_BUNDLE_ADVICE)
    else:
        lines.append("First error: " + str(next(iter(failures.values()))[1]))
    return lines


def url_failure_log_line(failures):
    """url_failure_summary() as one log line, or None when nothing failed.

    For the command's own log (krunner.log, kospex.log). A scheduled
    `krunner osi -next` has nobody watching its output, and kospex_query.log
    has only one warning per failed request, so this is the line that says
    the run's lookups failed and why. The advice paragraph is left out; a
    pointer to it replaces it.
    """
    lines = url_failure_summary(failures)
    if not lines:
        return None
    line = " ".join(lines[:2])
    if any("SSL" in name for name in failures):
        line += (" Set REQUESTS_CA_BUNDLE (`kospex connectivity` finds a bundle "
                 "that works).")
    return line

def get_extension(filename):
    """
    Return the extension of the given filename, or the filename if it doesn't have an extension
    """
    base_filename = os.path.basename(filename)
    f_path, f_ext = os.path.splitext(base_filename)
    if f_ext:
        return f_ext
    # Otherwise return the filename
    return f_path

def extract_github_username(author_email):
    """
    Extract the github username from the author_email, where the privacy settings are honored.
    E.g. 123489589+gh-username@users.noreply.github.com
    Should produce gh-username
    """
    if author_email:
        return author_email.split("@")[0].split("+")[-1]


def developer_identity(author_email):
    """
    (name, github_login) to head a developer's page with.

    github_login is set only for a GitHub privacy address of a person: any
    other address says nothing about a GitHub account, and a [bot] name is an
    app, not a user. git accepts any text as an email, so a name that isn't
    shaped like a login is not linked either.
    """
    local, _, domain = (author_email or "").partition("@")
    if domain.lower() != "users.noreply.github.com":
        return local, None
    name = re.sub(r"^\d+\+", "", local)
    return name, name if re.fullmatch(r"[A-Za-z0-9_-]+", name) else None




def find_repos(directory):
    """ Find all git repos in the directory and subdirectories"""
    repos = []

    #results = glob.glob(directory + "/**/.git", recursive=True)
    #for file in results:
    #    git_dir = file.replace("/.git", "")
    #    repos.append(git_dir)

    for root, dirs, files in os.walk(directory):
        if '.git' in dirs:
            #repos.append(os.path.join(root, '.git'))
            repos.append(root)

    return repos

def validate_params(**kwargs):
    """ Validate the cli parameters """
    #if kwargs.get('before') and kwargs.get('after'):
    #    raise ValueError("You can't specify both -before and -after")

    if kwargs.get('previous') and kwargs.get('next'):
        raise ValueError("You can't specify both -previous and -next")

    if kwargs.get('before') and kwargs.get('hash'):
        raise ValueError("You can't specify both -before and -hash")

    if kwargs.get('after') and kwargs.get('hash'):
        raise ValueError("You can't specify both -after and -hash")

    if kwargs.get('repo') and kwargs.get('repo_id'):
        raise ValueError("You can't specify both -repo (directory) and -repo_id")

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def terminal_safe(value) -> str:
    """`value` as a string with C0 and C1 control characters removed (CWE-150).

    For text from outside kospex printed to a terminal: rich passes ESC (0x1b)
    and CSI (0x9b) through unchanged, even with markup=False, so a string
    holding an escape sequence could retitle the window, clear the screen or
    hide what is printed after it. Newlines go too, so use it on one-line
    values and join the results. None is "".
    """
    return "" if value is None else _CONTROL_CHARS.sub("", str(value))


def age_label(days) -> str:
    """A short age for whole days: "<1d", "45d", "11m", "2y 4m", or "" for None.

    Under 60 days it counts days; from there, months rounded to the nearest
    (30.4375 days each), shown as years and months from 12 months up.
    Under a day is "<1d", not "today": the days are elapsed, so a release
    from late yesterday is under a day old but not published today.
    """
    if days is None:
        return ""
    if days < 1:
        return "<1d"
    if days < 60:
        return f"{days}d"
    months = round(days / 30.4375)
    if months < 12:
        return f"{months}m"
    years, months = divmod(months, 12)
    return f"{years}y {months}m" if months else f"{years}y"


def days_ago(dt_str: str) -> float:
    """ Convert an ISO datetime string to days ago"""
    # Parse the datetime string
    # TODO check why we need to do this.
    # TODO - Also check why we sometimes get nulls in github.com~mergestat~mergestat
    if dt_str:
        dt_str = dt_str.replace("Z","+00:00")
    else:
        return 0.0

    dt = None
    try:
        dt = datetime.fromisoformat(dt_str)
    except ValueError as e:
        # Get a logger for this utility function
        logger = get_kospex_logger('kospex_utils')
        logger.error(f"Error parsing date '{dt_str}': {e}")
        # Try to do something else
        if "T" in dt_str:
            dt_str = dt_str.split("T")[0]
            dt = datetime.fromisoformat(dt_str).astimezone(timezone.utc)
        return None

    # Current datetime in UTC
    now = datetime.now(timezone.utc)

    # Calculate the difference in days
    delta = now - dt
    days_difference = delta.total_seconds() / (24 * 3600)

    # Return the difference rounded to two decimal places
    return round(days_difference, 2)

def days_ago_iso_date(days):
    """ Convert an integer 'days ago' to an ISO datetime string"""
    days_ago = int(days)
    #start_date = (datetime.utcnow() - timedelta(days=days)).isoformat() + 'Z'
    start_date = (datetime.utcnow() - timedelta(days=days_ago)).isoformat()
    return start_date

def date_days_ago(given_date, num_days):
    """
    This function takes a date and a number of days as input and returns the date
    going back the specified number of days.
    """

    # Convert the given date to a datetime object
    start_date = datetime.fromisoformat(given_date)

    # Calculate the number of days to go back
    days_to_go_back = timedelta(days=num_days)

    # Subtract the number of days from the start date to get the new date
    new_date = start_date - days_to_go_back

    # Convert the new date back to a string in ISO format
    return new_date.isoformat()

def generate_date_ranges(to_date, days_apart, previous_days):
    """
    This function calulcalates a set of dates,
    with the to_date and the the days_apart
    being the number of days between a from and to date (e.g 7 days for a week)
    and the previous_days being the number of days to go back from the to_date
    Eg. to_date = "2024-01-07", days_apart = 5, previous_days = 365
    would return the following date ranges:
    [
        {
            'from_date': '2023-01-02T00:00:00',
            'to_date': '2023-01-07T00:00:00',
        }
        {
            'from_date': '2024-01-02T00:00:00',
            'to_date': '2024-01-07T00:00:00',
        },

    ]
    So we have the current year and the previous year
    """
    # TODO - Think about how to handle timezone, these functions are ignorant of that
    # Parse the to_date to a datetime object
    current_to_date = datetime.fromisoformat(to_date)
    # Calculate the start date for the first range
    from_date = current_to_date - timedelta(days=days_apart)

    date_format = '%Y-%m-%dT%H:%M:%S%z'

    # List to hold the date ranges
    date_ranges = []

    older_to_date = current_to_date - timedelta(days=previous_days)
    older_from_date = older_to_date - timedelta(days=days_apart)

    recent_range = {
            'from_date': from_date.strftime(date_format),
            'to_date': current_to_date.strftime(date_format),
        }

    previous_range = {
            'from_date': older_from_date.strftime(date_format),
            'to_date': older_to_date.strftime(date_format),
    }

    # Add the oldest date range first
    date_ranges.append(previous_range)
    # Add the most recent date range
    date_ranges.append(recent_range)

    return date_ranges



def _parse_datetime(value: str) -> datetime:
    """Parse a timestamp, ISO 8601 fast path first.

    datetime.fromisoformat (C, and since Python 3.11 accepting 'Z', offsets, a
    space separator and date-only strings) handles every timestamp kospex
    stores, at ~70x the speed of dateutil.parser.parse. dateutil stays as the
    fallback, so any other format behaves exactly as before, including raising
    on the same input. developers() parses two per developer, so on a large
    estate this was most of its runtime.
    """
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return parser.parse(value)


def days_between_datetimes(datetime1: str, datetime2: str, min_one=None) -> float:
    """
    Calculate the difference in days between two ISO 8601 formatted datetime strings.
    If min_one is set to True, the function will return at least one day
      if the difference is less than one day.
    """
    # Parse the ISO 8601 formatted datetime strings
    d1 = _parse_datetime(datetime1)
    d2 = _parse_datetime(datetime2)

    # Calculate the absolute difference in days
    try:
        difference = abs((d2 - d1).total_seconds() / 86400)  # Convert seconds to days
    except ValueError as e:
        # Get a logger for this utility function
        logger = get_kospex_logger('kospex_utils')
        logger.error(f"Error calculating difference between '{datetime1}' and '{datetime2}': {e}")
        return 0

    # Return the difference rounded to one decimal place
    days = round(difference, 1)
    if min_one:
        return max(days, 1)
    return days

def find_git_base(filename):
    """
    Find the base Git directory for a given file path or directory.

    :filename: The filename for which to find the Git base directory.
    :return: The path to the base Git directory, or None if not found.
    """
    # Get the absolute path of the file
    file_path = os.path.abspath(filename)

    # Start checking from the directory of the file
    directory = os.path.dirname(file_path)
    if os.path.isdir(filename):
        directory = filename

    while os.path.isdir(directory):
        # exists, not isdir: in a linked worktree or a submodule `.git` is a
        # FILE pointing at the real git dir. isdir walked past it to the
        # enclosing checkout, so a file in a worktree was attributed to the
        # main checkout's HEAD.
        if os.path.exists(os.path.join(directory, '.git')):
            return directory

        # Move up one directory
        parent = os.path.dirname(directory)
        if parent == directory:
            # Reached the root directory without finding .git
            return None

        directory = parent

    return None

# Days since the last commit at which development_status() moves to the next
# band. Module constants so pages that explain the bands quote these numbers.
DEV_STATUS_ACTIVE_DAYS = 90
DEV_STATUS_AGING_DAYS = 180
DEV_STATUS_STALE_DAYS = 365

def development_status(days, active_limit=DEV_STATUS_ACTIVE_DAYS,
                       aging_limit=DEV_STATUS_AGING_DAYS, stale_limit=DEV_STATUS_STALE_DAYS):
    """Get the development status of a repo based on the number of days since the last commit"""

    if days is None:
        return "Unknown"

    if isinstance(days, str):
        days = days_ago(days)

    if days <= active_limit:
        return "Active"
    elif active_limit < days <= aging_limit:
        return "Aging"
    elif aging_limit < days <= stale_limit:
        return "Stale"
    else:
        return "Unmaintained"

def get_development_status_options():
    """Get the development status options"""
    return ["Active", "Aging", "Stale", "Unmaintained"]

def extract_git_rename_paths(s):
    """ Extract all the 'path => path' git rename occurrences from the input string"""
    # Regular expression pattern to match multiple 'path => path' occurrences
    pattern = r'{[^{]* => [^}]*}'

    # Find all non-overlapping matches in the input string
    matches = re.findall(pattern, s)

    # Return the list of matched parts
    return matches

def extract_git_rename_values(event_str):
    """ split on => and return the old and new values"""
    # Check if the string contains '=>'
    if '=>' not in event_str:
        return None
    # Remove the curly braces
    event_str = event_str.replace('}', '')
    event_str = event_str.replace('{', '')
    #print(event_str)
    return event_str.split(' => ')

def parse_git_rename_event(event_str):
    """ Parse a git rename event and return the new path"""
    # Split the string into segments based on ' => ' within curly braces
    #segments = re.split(r'\{([^}]*)\}', event_str)
    #segments = re.split(r'{[^{]* => [^}]*}', event_str)

    renames = extract_git_rename_paths(event_str)
    for rename in renames:
        old, new = extract_git_rename_values(rename)
        event_str = event_str.replace(rename, new)

    if renames:
        # A directory-level rename (a file moved up/down a level) renders with
        # an empty brace side, e.g. ".github/{workflows => }/dependabot.yml".
        # Substituting the empty side leaves a doubled slash (or a leading
        # slash when the file moved to the repo root); collapse to the
        # canonical repo-relative path so it matches the working-tree path.
        # Guarded on `renames` so non-rename inputs (including legitimate
        # leading-slash paths) are returned untouched.
        event_str = re.sub(r"/{2,}", "/", event_str).lstrip("/")

    elif " => " in event_str:
        # git only uses the brace form when the old and new paths share a
        # common leading directory or trailing component. With nothing in
        # common (a root-level file moved into a subdirectory, or an extension
        # change) the whole field is a bare "old => new" — keep the new path,
        # which is the one that exists in the working tree.
        event_str = event_str.split(" => ", 1)[1]

    return event_str

#def parse_git_rename_event(event_str):
#    """ Parse a git rename event and return the new path"""
    # Split the string into segments based on ' => ' within curly braces
    #segments = re.split(r'\{([^}]*)\}', event_str)
#    segments = re.split(r'{[^{]* => [^}]*}', event_str)

    # Process each segment
#    for i in range(1, len(segments), 2):
#        print(segments[i])
#        old, new = segments[i].split(' => ')
#        segments[i] = new

    # Reassemble the path
#    return ''.join(segments)

def _decode_org(org_encoded):
    """Decode an encoded org ('group~~subgroup' -> 'group/subgroup'), or None.

    A lone '~' left after decoding separates an org from a repo, so the string
    is not an org. This is what keeps a repo_id and an org_key disjoint:
    kospex_web.get_id_params tries parse_org_key first, and a parser accepting
    both shapes would scope every repo page to an org that does not exist.
    """
    org = org_encoded.replace("~~", "/")
    if "~" in org:
        return None
    return org

def parse_repo_id(repo_id):
    """Parse a repo_id into its components, or None if it is not one.

    The org may itself be a hierarchy -- a GitLab group/subgroup, or an Azure
    DevOps organisation/project. `generate_repo_id` encodes the '/' as '~~', so
    such an id has more than three '~'-separated segments and must NOT be
    parsed by splitting on '~' and indexing. Peel the ends off the string
    instead and decode the middle.

    Returned keys:
      org      -- decoded, with a real '/' (matches the _git_owner column)
      org_key  -- still ENCODED. It is used as a URL path segment
                  (/org/{org_key}, /graph/{org_key}), so a '/' in it would
                  split the route into two segments.
    """
    if not repo_id or not isinstance(repo_id, str):
        return None

    if "~" not in repo_id:
        return None
    git_server, rest = repo_id.split("~", 1)

    if "~" not in rest:
        return None
    org_encoded, repo = rest.rsplit("~", 1)

    org = _decode_org(org_encoded)
    if not git_server or not repo or org is None:
        return None

    return {
        'git_server': git_server,
        'org': org,
        'repo': repo,
        'repo_id': repo_id,
        'org_key': f"{git_server}~{org_encoded}",
    }

def parse_org_key(org_key):
    """Parse an org_key into its components, or None if it is not one.

    Mirrors parse_repo_id: the org may be a hierarchy encoded with '~~', so
    split off the server with maxsplit=1 and decode the remainder. Splitting on
    every '~' and requiring exactly two parts rejected every nested org.
    """
    if not org_key or not isinstance(org_key, str):
        return None

    if "~" not in org_key:
        return None
    git_server, org_encoded = org_key.split("~", 1)

    org = _decode_org(org_encoded)
    if not git_server or org is None:
        return None

    return {
        'git_server': git_server,
        'org': org,
        'org_key': org_key,
    }

def get_last_commit_info(filename,remote=None):
    """ Get the last commit info for a given file."""

    # TODO: check if remote = false, and then
    # We won't run the git remote data

    is_dir = False

    if os.path.isdir(filename):
        is_dir = True

    original_dir = os.getcwd()

    abs_path = os.path.abspath(filename)
    basefile = os.path.basename(abs_path)
    if is_dir:
        file_dir = abs_path
    else:
        file_dir = os.path.dirname(abs_path)

    default = { 'file_path': filename }

    # TODO: Check if the file is in a git repo

    try:
        # Get the last commit for the file
        os.chdir(file_dir)
        basefile_quoted = shlex.quote(basefile)

        last_cmd = f"git log -1 --pretty=format:'%H|%ad|%cd' --date=iso-strict -- {basefile_quoted}"
        if is_dir:
            last_cmd = "git log -1 --pretty=format:'%H|%ad|%cd' --date=iso-strict"

        commit_info = subprocess.check_output(
            shlex.split(last_cmd),
            encoding='utf-8'
        )

        remote = get_git_remote_url(file_dir)
        if remote:
            # remove the .git extension if present
            remote = remote.removesuffix('.git')

        # Check we actually have a git result
        if not commit_info:
            default['repo'] = remote
            # Set a flag for unmanaged
            default['unmanaged'] = True
            # TODO - fix to debug logging
            print(f"{filename} does not appear to be managed by git.")
            return default

        # If we're here, we must have gotten a git result

        # Split the output to get commit hash, author date, and committer date
        commit_hash, author_date, committer_date = commit_info.strip().split('|', 2)

        os.chdir(original_dir)

        return {
            'file_path': filename,
            'author_when': author_date,
            'committer_when': committer_date,
            'days_ago': days_ago(author_date),
            'status': development_status(days_ago(author_date)),
            'repo': remote,
            'commit_hash': commit_hash
        }

    except subprocess.CalledProcessError as e:
        # Get a logger for this utility function
        logger = get_kospex_logger('kospex_utils')
        logger.error(f"Git command failed for {filename}: {e}")
    except Exception as e:
        logger = get_kospex_logger('kospex_utils')
        logger.error(f"Unexpected error for {filename}: {e} (potentially not managed by git)")
        default['error'] = "Potentially not managed by git"
        default['unmanaged'] = True
    finally:
        os.chdir(original_dir)

    return default

def get_all_last_commit_info(file_list):
    """ Get the last commit info for a list of files"""

    records = []

    for f in file_list:
        #details = { "file_path": f }
        details = get_last_commit_info(f)
        if details and details.get("repo"):
            details["repo"] = extract_git_url(details["repo"])
        else:
            print(f"Error getting last commit information for {f}")

        records.append(details)

    return records

def get_git_metadata(file_list):
    """ Get the last commit info for a list of files"""

    records = []

    for f in file_list:
        #details = { "file_path": f }
        details = get_last_commit_info(f)

        if details and details.get("repo"):
            details["repo"] = extract_git_url(details["repo"])
        else:
            print(f"Error getting last commit information for {f}")

        records.append(details)

    return records

def init_repo_stats():
    """ Initialize the repo stats dictionary"""
    stats = {}
    for status in get_development_status_options():
        stats[status] = 0

    return stats

def repo_stats(records, fieldname):
    """ Get the stats for a given field in a list of records"""
    # Get the list of values for the given field
    stats = init_repo_stats()
    #for status in get_development_status_options():
    #    stats[status] = 0

    for item in records:
        lookup = item.get(fieldname)
        if lookup:
            last_seen = days_ago(lookup)
            status = development_status(last_seen)
            stats[status] += 1
        #last_seen = days_ago(item.get(fieldname))
        #status = development_status(last_seen)
        #stats[status] += 1

    return stats

def add_status(record,status):
    """
    Add the status to the count in the record.
    """
    if status in get_development_status_options():
        record[status] += 1
    else:
        print(f"Invalid status: {status}")

    return record

def get_repo_stats_table(stats=None, fieldname=None):
    """
    Return a Pretty Table for the repo stats.
    Should have the columns: repo = {Active: #, Aging: #, Stale: #, Unmaintained: #}
    fieldname will usually be "repo" or "Repo Status", but can pass in anything
    """
    if not fieldname:
        fieldname = "Repo"
    table = PrettyTable()
    table.field_names = [fieldname, "Active", "Aging", "Stale", "Unmaintained"]
    table.align[fieldname] = "l"
    table.align["Active"] = "r"
    table.align["Aging"] = "r"
    table.align["Stale"] = "r"
    table.align["Unmaintained"] = "r"

    if stats:
        for repo, status in stats.items():
            table.add_row([repo, status["Active"], status["Aging"],
                           status["Stale"], status["Unmaintained"]])

    return table

def get_dependency_files_table(list_of_commit_info, images=None):
    """ Take a list of commit info requests and return a Pretty Table """

    table = PrettyTable()
    if images:
        table.field_names = ["base_image", "type", "File path", "Author Date", "Committer Date",
                         "Days Ago", "Status", "Repo", "Repo Status"]
        table.align["base_image"] = "l"
        table.align["type"] = "l"

    else:
        table.field_names = ["File path", "Author Date", "Committer Date",
                         "Days Ago", "Status", "Repo", "Repo Status"]

    table.align["File path"] = "l"
    table.align["Repo"] = "l"
    table.align["Repo Status"] = "l"
    table.align["Status"] = "l"
    table.align["Days Ago"] = "r"

    for commit_info in list_of_commit_info:

        table_row = []
        if images:
            table_row.append(commit_info['base_image'])
            table_row.append(commit_info['type'])

        table_row.extend((
            commit_info.get('file_path'),
            commit_info.get('author_date'),
            commit_info.get('committer_date'),
            commit_info.get('days_ago'),
            commit_info.get('status'),
            commit_info.get('repo'),
            commit_info.get('repo_status'),
        ))

        table.add_row(table_row)

    return table

def count_key_occurrences(array_of_dicts, key):
    """ Count the number of occurrences of a key in an array of dictionaries"""
    # This dictionary will store the count of occurrences for each value
    value_counts = {}

    for dictionary in array_of_dicts:
        # Check if the key exists in the dictionary
        if key in dictionary:
            value = dictionary[key]
            # Increment the count for this value
            if value in value_counts:
                value_counts[value] += 1
            else:
                value_counts[value] = 1

    return value_counts


def list_dict_2_csv(list_of_dicts, csv_file, headers=None):
    """ Write a list of dictionaries to a csv file"""
    # Get the keys from the first dictionary
    keys = list_of_dicts[0].keys()
    if headers:
        keys = headers

    # Open the csv file for writing
    with open(csv_file, 'w', newline='', encoding='utf-8') as output_file:
        # Create a csv writer object
        dict_writer = csv.DictWriter(output_file, keys)

        # Write the header row
        dict_writer.writeheader()

        # Write the remaining rows
        dict_writer.writerows(list_of_dicts)

# How every subprocess's output is decoded: pass as **SUBPROCESS_TEXT in place
# of text=True. git prints path bytes as they are with core.quotePath=false
# (#116) and commit metadata with no encoding header as raw bytes, so one
# filename or author name that isn't UTF-8, anywhere in a repo's history, made
# a strict decode fail the command for the whole repo (#479). "replace" turns
# each invalid byte into U+FFFD, which is how commit_files already stores such
# a path, so the paths still match; "surrogateescape" would give strings that
# match nothing and that sqlite3 refuses to bind.
# tests/test_non_utf8_git_output.py fails on a new strict decode.
SUBPROCESS_TEXT = {"encoding": "utf-8", "errors": "replace"}


def get_directory_size(directory):
    """
    Get the size of a directory in kilobytes.

    :param directory: Path to the directory
    :return: Size of the directory in kilobytes
    """
    # Running the 'du' command with '-s' (summarize) and '-k' (kilobytes) options
    result = subprocess.run(['du', '-sk', directory],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            **SUBPROCESS_TEXT)

    if result.stderr:
        raise OSError(f"Error in du command: {result.stderr}")

    # The output is in the format "size\t directory\n", we split by tab and get the first element
    size_kb = int(result.stdout.split()[0])
    return size_kb

#git rev-parse HEAD

def get_git_hash(directory):
    """ Get the git hash for a given directory using the 'git rev-parse HEAD' command"""
    return run_git_command(directory,['rev-parse', 'HEAD'])

def get_git_remote_url(directory):
    """ Get the git remote url for a given directory using
    the 'git remote get-url origin' command"""
    return run_git_command(directory,['remote', 'get-url', 'origin'])

def run_git_command(directory, args):
    """ Generic function to run a git command in a given directory"""
    result = None
    #return subprocess.check_output(['git', '-C', directory] + args).decode().strip()
    try:
        result = subprocess.check_output(['git', '-C', directory] + args,
                                         **SUBPROCESS_TEXT).strip()
    except subprocess.CalledProcessError as e:
        # Get a logger for this utility function
        logger = get_kospex_logger('kospex_utils')
        logger.error(f"Git command failed in {directory}: {e}")
        logger.debug(f"Directory {directory} is probably not a git repo or is empty but initialized")

    return result


def get_git_stats(directory, last_days=None):
    """ Return some basic git stats for a given directory"""
    if not os.path.isdir(os.path.join(directory, '.git')):
        raise ValueError("The specified directory is not a Git repository.")

    if not last_days:
        last_days = 90

    #def run_git_command(args):
    #    return subprocess.check_output(['git', '-C', directory] + args).decode().strip()

    # Get first and last commit dates
    #  git log --pretty=format:"%ci" --max-parents=0 HEAD
    #first_commit_date = run_git_command(['log', '--reverse', '--format=%ci', '-1'])
    first_commit_date = run_git_command(directory,['log',
                                                   '--pretty=format:%cI',
                                                   '--max-parents=0', 'HEAD'])

    last_commit_date = run_git_command(directory,['log', '--format=%cI', '-1'])

    # Count total number of commits
    total_commits = int(run_git_command(directory,['rev-list', '--count', 'HEAD']))

    # Calculate the total size of the directory and the .git directory

    # Get Git remote URL
    git_remote_url = run_git_command(directory,['remote', 'get-url', 'origin'])

    # Get the long hash
    current_hash = get_git_hash(directory)#,['rev-parse', 'HEAD'])

    # Get Git remote URL
    #git_remote_url = run_git_command(directory,['remote', 'get-url', 'origin'])
    git_remote_url = get_git_remote_url(directory)

    total_size = get_directory_size(directory)

    git_dir_size = get_directory_size(os.path.join(directory, '.git'))

    # Size of the repo without .git data
    repo_size_without_git = total_size - git_dir_size

    # Count total and unique authors (based on their email address)
    authors = run_git_command(directory,['log', '--format=%aE'])
    unique_authors = set(authors.splitlines())
    total_authors = len(unique_authors)

    # Count unique authors in the last X days
    since_date = (datetime.now() - timedelta(days=last_days)).strftime('%Y-%m-%d')
    recent_authors = run_git_command(directory,['log', '--since', since_date, '--format=%aN'])
    unique_recent_authors = len(set(recent_authors.splitlines()))

    status = development_status(last_commit_date)

    return {
        'first_commit': first_commit_date,
        'last_commit': last_commit_date,
        'total_commits': total_commits,
        'hash': current_hash,
        'remote_url': git_remote_url,
        'total_size': total_size,
        'git_dir_size': git_dir_size,
        'repo_size_without_git': repo_size_without_git,
        'total_authors': total_authors,
        'unique_recent_authors': unique_recent_authors,
        'status': status
    }

def get_first_commit_date(directory):
    """ Get the first commit date for a given directory"""
    first_commit_date = ""
    try:
        first_commit_date = run_git_command(directory,['log', '--pretty=format:%cI',
                                                       '--max-parents=0', 'HEAD'])
    finally:
        pass

    return first_commit_date

def get_last_commit_date(directory):
    """ Get the first commit date for a given directory"""
    last_commit_date = ""
    try:
        last_commit_date = run_git_command(directory,['log', '--format=%cI', '-1'])

    finally:
        pass

    return last_commit_date


def parse_sql_create_columns(sql):
    ''' A function to return a dict of column names and types from a SQL CREATE statement
    Regular expression to find column names and types
    It looks for patterns like [column_name] data_type, '''
    pattern = r'\[(.+?)\]\s+(\w+)'

    # Find all matches in the SQL statement
    matches = re.findall(pattern, sql)

    # Create a dictionary with column names and types
    column_types = {column: datatype for column, datatype in matches}

    return column_types

def parse_sql_primary_keys(sql):
    ''' A function to return a list of primary keys from a SQL CREATE statement'''
    # Regular expression to find the primary key definition
    # It looks for the pattern PRIMARY KEY(column1, column2, ...)
    pattern = r'PRIMARY KEY\((.+?)\)'

    # Find the primary key definition in the SQL statement
    match = re.search(pattern, sql)

    # Extract the column names from the primary key definition
    # Splitting by comma to get individual columns
    primary_keys = match.group(1).split(',') if match else []

    # Removing potential whitespace and brackets around column names
    primary_keys = [key.strip().strip('[]') for key in primary_keys]

    return primary_keys

def extract_git_url(url):
    """ Extract the Git URL from a string"""
    # Function to extract the web Git URL
    # from examples like this:
    # "git+https://example.com/apollographql/react-apollo.git"
    # "git+ssh://git@example.com/palantir/blueprint.git"
    # "git+ssh://git@github.com/palantir/blueprint.git"

    if url is None:
        return None

    # Remove .git at the end
    if url.endswith('.git'):
        url = url[:-4]

    # Remove git+ at the beginning
    if url.startswith('git+'):
        url = url[4:]

    # Change SSH URLs to HTTPS URLs (for any domain)
    ssh_pattern = r'ssh://git@(.*?)/(.+)'
    match = re.match(ssh_pattern, url)
    if match:
        domain = match.group(1)
        repo = match.group(2)
        url = f'https://{domain}/{repo}'

    # if we have a https https://user@example.com/org/repo
    if "@" in url:
        parts = url.split('@')
        if len(parts) == 2:
            # If a username is found, reconstruct the URL without it
            url = 'https://' + parts[1]

    if url.startswith("git:"):
        url = url.replace("git:", "https:")

    return url

def merge_dicts(dict1, dict2):
    merged_dict = {}

    # Add all keys from dict1 with their values under 'recent'
    for key in dict1:
        merged_dict[key] = {'recent': dict1[key]}

    # Add/Update keys from dict2 with their values under 'previous'
    for key in dict2:
        if key in merged_dict:
            merged_dict[key]['previous'] = dict2[key]
        else:
            merged_dict[key] = {'previous': dict2[key]}

    # Ensuring that each key has both 'recent' and 'previous' entries
    for key in merged_dict:
        merged_dict[key].setdefault('recent', None)
        merged_dict[key].setdefault('previous', None)

    return merged_dict

def get_values_by_keys(my_dict, my_list):
    """
    Take a dictionary and a list of strings as input.
    Return a list of values from the dictionary corresponding to the keys in the list.
    If a key is not found in the dictionary, an empty string is returned.

    Args:
        my_dict: A dictionary.
        my_list: A list of strings.

    Returns:
        A list of values from the dictionary corresponding to the keys in the list.
    """

    results = []
    for key in my_list:
        results.append(my_dict.get(key, ""))  # Use get() to handle missing keys gracefully

    return results

def extract_db_date(date_str):
    """ Extract a date from a string which often is returned by the database."""
    # Function to extract a date from a string
    # Where it looks like 2014-04-03T15:06:24-06:00 or 2014-04-03 15:06:24-06:00
    # We are expecting YYYY-MM-DD
    # It looks for patterns like "2021-01-01" or "2021/01/01"
    pattern = r'(\d{4}[-/]\d{2}[-/]\d{2})'

    if "T" in date_str:
        date_str = date_str.split("T")[0]

    # Check it looks like the pattern above
    match = re.search(pattern, date_str)

    if match:
        return date_str
    else:
        return None

def file_metadata_prettytable():
    """ Return a prettytable object for the file metadata table.
        file_path, Language, tags
    """
    table = PrettyTable()
    headers = ["Filename", "Type", "Tags"]
    table.field_names = headers
    table.align["Filename"] = "l"
    table.align["Type"] = "l"
    table.align["Tags"] = "l"

    return table

def get_krunner_directory():
    """ Return the krunner directory.

    Returns:
        str: Path to the krunner directory for batch processing.
    """
    from kospex.habitat_config import HabitatConfig
    return str(HabitatConfig.get_instance().krunner_dir)

def get_keyvalue_table(details=None):
    """ Return a prettytable object for the keyvalue query."""

    table = PrettyTable()
    table.field_names = ["key", "value"]
    table.align["key"] = "l"
    table.align["value"] = "l"

    if details:
        for key, value in details.items():
            table.add_row([key, value])

    return table

def convert_to_percentage(data):
    """
    Take a dictionary with numerical values as input,
    calculate the total and return a dict with the same keys
    and their percentage value of the total
    """
    # Calculate the total sum of all values in the dictionary
    total = sum(data.values())
    # Create a new dictionary where each value is the percentage of the total
    percentage_data = {}
    if total and total > 0:
        for key, value in data.items():
            percentage = (value / total) * 100
            percentage_data[key] = round(percentage, 2)

    return percentage_data

def get_status_legend():
    """Return a rich Table legend describing the development statuses.

    Statuses come from development_status() with the default thresholds
    (active_limit=90, aging_limit=180, stale_limit=365).
    """
    table = RichTable(title="Status legend", title_style="dim", show_edge=True)
    table.add_column("Status", style="dim")
    table.add_column("Meaning", style="dim")
    table.add_row("Active", "commit within last 90 days")
    table.add_row("Aging", "last commit 91-180 days ago")
    table.add_row("Stale", "last commit 181-365 days ago")
    table.add_row("Unmaintained", "no commit in over 365 days")
    return table

def print_table(table, console):
    """Print a rich Table, without truncating it when stdout isn't a terminal.

    Piped or redirected, rich assumes 80 columns and cuts long values with an
    ellipsis, so `kgit pull --check | grep acme` would quietly lose the end of a
    long repo_id. In that case print at the table's natural width instead, so
    what is piped is complete (as it was with PrettyTable). A terminal keeps
    rich's normal fit-to-width behaviour.

    Pass a Console(markup=False): on a terminal the table is printed through
    the caller's console, and print(markup=False) does not reach table cells.
    """
    if console.is_terminal:
        console.print(table)
        return
    # markup=False whatever the caller's console: cells hold git metadata
    # (CWE-150). Measure with it too: measuring renders the cells.
    wide = RichConsole(file=console.file, width=100000, markup=False)
    natural = RichMeasurement.get(wide, wide.options, table)
    RichConsole(file=console.file, width=max(natural.maximum, console.width),
                markup=False).print(table)

def get_status_table(status):
    """
    Return a rich Table for the status results
    ("Active", "Aging", "Stale", "Unmaintained").
    Row 1 = raw counts, row 2 = percentages.
    """

    total = sum(status.values())
    status_percentage = convert_to_percentage(status)
    # Need to run convert first, or the generic function
    # will include the percentage values in the calculation
    status["Total"] = total
    status_percentage["Total"] = 100

    headers = ["Active", "Aging", "Stale", "Unmaintained", "Total"]
    table = RichTable()
    for header in headers:
        table.add_column(header, justify="right")

    table.add_row(*[str(status.get(key, 0)) for key in headers])
    table.add_row(*[f"{status_percentage.get(key, 0)}%" for key in headers])

    return table

def parse_docker_image(image):
    """
    Take a Docker image and return a Dict with the keys
    registry (default to docker.io), namespace, image_name and tag.
    """

    registry = "docker.io"
    namespace = None
    image_name = None
    tag = ""

    if not "/" in image:
    # No slash, so no namespace or registry
    # E.g. postgres:14
    # or python

        if ":" in image:
            image_name, tag = image.split(":")
        else:
            image_name = image

    else:
        # Handle namespace and/or registry
        # We have a slash if we're here
        element, image_name = image.split("/", 1)

        # Once we've split, if we see a dot, it's probably a registry
        # E.g. ghcr.io
        # TODO - think how to check for URLS, this should still work it if has a .
        # but MAY miss some cases like https://Registry:8000
        if "." in element:
            registry = element
        else:
            namespace = element

        if "/" in image_name:
            #if namespace:
            #    print("WARNING: already had a namespace, overwriting")
            # TODO - Log if we already had a namespace
            namespace, image_name = image_name.split("/", 1)

        if ":" in image_name:
            image_name, tag = image_name.split(":")

    return {
            "registry": registry,
            "namespace": namespace,
            "image": image_name,
            "tag": tag,
            "raw": image
        }


def validate_only_one(params, message, exit_required=None):
    """
    Validate that one of the parameters is set.
    """
    # Only set the exit_required flag if it's not already set
    # an it's NOT False
    # E.g. if it's False, we don't want to override it and exit
    if exit_required is None:
        exit_required = True

    if sum(params) != 1:
        logger = get_kospex_logger('kospex_utils')
        logger.error(message)
        print(f"ERROR: {message}")  # Keep CLI output for user
        if exit_required:
            exit(1)

def get_scc_build_effort(directory):
    """
    Run the 'scc' command and capture the output relating to
    the estimated cost, schedule, and people required.
    """

    try:
        result = subprocess.run(['scc', directory], capture_output=True, **SUBPROCESS_TEXT, check=True)
        output = result.stdout
    except subprocess.CalledProcessError as e:
        logger = get_kospex_logger('kospex_utils')
        logger.error(f"scc command failed: {e}")
        return None

    # Define a dictionary to store the parsed results
    results = {}

    # Define the regular expressions for parsing the output
    cost_pattern = r"Estimated Cost to Develop \(organic\) \$(\d+,\d+|\d+)"
    schedule_pattern = r"Estimated Schedule Effort \(organic\) ([\d.]+) months"
    people_pattern = r"Estimated People Required \(organic\) ([\d.]+)"

    cost_match = re.search(cost_pattern, output)
    schedule_match = re.search(schedule_pattern, output)
    people_match = re.search(people_pattern, output)

    # If matches are found, convert them to float and store them in the dictionary
    if cost_match:
        results['cost'] = float(cost_match.group(1).replace(',', ''))
    if schedule_match:
        results['schedule'] = float(schedule_match.group(1))
    if people_match:
        results['people'] = float(people_match.group(1))

    return results

def parse_mailmap(file_path):
    """
    Parse a .mailmap file and return a list of Dict with
    proper_name
    proper_email
    commit_email
    commit_name
    Depending on what was included in the file
    """
    result = []
    with open(file_path, 'r') as file:
        for line in file:

            line = line.strip()

            if line and not line.startswith('#'):
                parts = line.split('<')
                entry = {}

                if len(parts) == 2:
                    # Example: Proper Name <proper@email.com>
                    entry['proper_name'] = parts[0].strip()
                    entry['proper_email'] = parts[1].rstrip('>').strip()
                elif len(parts) == 3:
                    # Example: Proper Name <proper@email.com> <commit@email.com>
                    # Example: Proper Name <proper@email.com> Commit Name <commit@email.com>
                    entry['proper_name'] = parts[0].strip()
                    entry['proper_email'] = parts[1].rstrip('>').strip()

                    email, name = parts[1].split('>')
                    entry['proper_email'] = email
                    name = name.lstrip().rstrip()

                    if name:
                        entry['commit_name'] = name
                    entry['commit_email'] = parts[2].rstrip('>').strip()

                else:
                    logger = get_kospex_logger('kospex_utils')
                    logger.warning(f"Parser error for mailmap line: {line}")
                    print(f"WARNING parser error for line: {line}")  # Keep CLI output for user

                if entry:
                    result.append(entry)

    return result

def is_base64(s):
    # Check if the string matches the Base64 pattern
    pattern = r'^[A-Za-z0-9+/]*={0,2}$'
    if not re.match(pattern, s):
        return False

    # Check if the length is valid (multiple of 4)
    if len(s) % 4 != 0:
        return False

    # Try to decode the string
    try:
        base64.b64decode(s)
        return True
    except:
        return False

def decode_base64(data):
    """
    Decode a base64 string and return the value
    or None if there's an error
    """
    decoded = None

    try:
        base64_bytes = data.encode('ascii')
        message_bytes = base64.b64decode(base64_bytes)
        decoded = message_bytes.decode('ascii')
        return decoded
    except:
        return None

def encode_base64(data):
    """
    Encode a base64 string and return the value
    or None if there's an error
    """
    encoded = None

    try:
        b64_bytes = base64.b64encode(data.encode("utf-8"))
        encoded = b64_bytes.decode('utf-8')
        return encoded
    except:
        return None



def get_status(days: int, thresholds: OrderedDict = None) -> str:
    """
    Determine status based on the number of days and configured thresholds.

    Args:
        days: Integer representing number of days
        thresholds: OrderedDict with status labels as keys and day thresholds as values

    Returns:
        String representing the status
    """
    if thresholds is None:
        # thresholds = OrderedDict({
        #     "Single day": 1,
        #     "< 3 months": 90,
        #     "< 6 months": 180,
        #     "< 1 year": 365,
        #     "< 2 years": 730,
        #     "5+ years": 1825
        # })
        thresholds = DEFAULT_STATUS_THRESHOLDS

    # Handle case where days is less than the first threshold
    if days <= list(thresholds.values())[0]:
        return list(thresholds.keys())[0]

    # Iterate through thresholds to find the correct status
    prev_threshold = 0
    for status, threshold in thresholds.items():
        if prev_threshold < days <= threshold:
            return status
        prev_threshold = threshold

    # If days is greater than all thresholds, return the last status
    #return list(thresholds.keys())[-1]
    return "2+ Years"

def get_status_distribution(data):
    """
    Take a list of Dicts, and calculate the percentages based on the
    DEFAULT_STATUS_THRESHOLDS categories
    Return an Order list of thresholds like
    "Single day" : 45.2
    """

    tenure_status = [entry['tenure_status'] for entry in data]

    # Count occurrences of each status
    status_counts = Counter(tenure_status)
    total_count = len(tenure_status)

    # Calculate percentages
    distribution = OrderedDict()
    all_thresholds = DEFAULT_STATUS_THRESHOLDS

    # TODO - See what our max threshold should be if any
    all_thresholds[DEFAULT_MAX_STATUS] = 20000

    for threshold in all_thresholds:
        count = status_counts[threshold]
        if count:
            distribution[threshold] = round((count / total_count) * 100, 2)
        else:
            distribution[threshold] = 0

    return distribution


def timer(logger=None, level=logging.INFO):
    """
    Configurable timer decorator for debugging function performance.

    Args:
        logger: Logger instance to use for output (optional, defaults to print)
        level: Logging level to use (default: logging.INFO)

    Returns:
        Decorator function

    Usage:
        @timer()  # Uses print for output
        def my_function():
            pass

        @timer(logger=logging.getLogger(__name__))
        def my_function():
            pass

        @timer(logger=logging.getLogger(__name__), level=logging.DEBUG)
        def my_function():
            pass
    """
    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            start = time.perf_counter()
            result = func(*args, **kwargs)
            end = time.perf_counter()
            duration = end - start
            message = f"{func.__name__} executed in {duration:.6f}s"
            if logger:
                logger.log(level, message)
            else:
                print(message)
            return result
        return wrapper
    return decorator


def filenames_by_repo_id(json_data):
    """
    Analyzes a JSON array and returns filename statistics.

    Args:
        json_data (list): List of dictionaries containing file information

    Returns:
        list: List of tuples containing (filename, occurrence_count, unique_repo_count)
    """
    filename_stats = {}

    for item in json_data:
        filename = item.get('Filename')
        repo_id = item.get('_repo_id')

        if filename is None:
            continue

        if filename not in filename_stats:
            filename_stats[filename] = {
                'count': 0,
                'repo_ids': set()
            }

        filename_stats[filename]['count'] += 1

        if repo_id is not None:
            filename_stats[filename]['repo_ids'].add(repo_id)

    # Convert to list of tuples
    result = []
    for filename, stats in filename_stats.items():
        result.append({
                    'Filename': filename,
                    'number': stats['count'],
                    'repos': len(stats['repo_ids'])
                })

    # Sort by filename for consistent output
    result.sort(key=lambda x: x['Filename'])

    return result
