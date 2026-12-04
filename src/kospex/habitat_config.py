"""
HabitatConfig - Centralized configuration management for kospex habitat.

This module provides a singleton class that manages all filesystem paths
and configuration settings for the kospex environment. It implements a
clear configuration precedence: Environment variables > Config file > Defaults.

Usage:
    from kospex.habitat_config import HabitatConfig

    config = HabitatConfig.get_instance()
    print(config.home)        # Path to ~/kospex
    print(config.code_dir)    # Path to ~/code
    print(config.db_path)     # Path to kospex.db
"""

import os
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Dict, Optional, Any

if TYPE_CHECKING:
    from kospex.private_packages import PrivatePackages


# kweb's secrets, in KOSPEX_HOME. Read by kospex.web_auth, never loaded into
# the environment.
AUTH_FILE_NAME = "kospex.auth.env"


def read_env_file(path, interpolate: bool = True) -> Dict[str, str]:
    """Read a kospex.env file into {KEY: value}.

    The one parser for kospex.env: KospexUtils.load_config() uses it to load
    the file into the environment, and HabitatConfig to read it directly, so
    the two cannot disagree about an `export ` prefix, an inline comment or
    quoting. It is python-dotenv's. A key with no `=` is skipped. `~` is not
    expanded here; the path properties expand it.

    With `interpolate` (the default), `${VAR}` in a value is substituted from
    the environment and earlier keys. The auth file passes False, so a secret
    is read exactly as written.
    """
    from dotenv import dotenv_values
    values = dotenv_values(path, interpolate=interpolate)
    return {k: v for k, v in values.items() if v is not None}


class HabitatConfig:
    """Centralized configuration management for kospex habitat.

    This singleton class manages all filesystem paths and configuration
    settings for the kospex environment.

    Configuration Precedence (highest to lowest):
        1. Environment variables (e.g., KOSPEX_DB, KOSPEX_CODE)
        2. Config file values (~/kospex/kospex.env)
        3. Default values

    KOSPEX_HOME and KOSPEX_CONFIG locate the config file, so they come from
    the environment (or the default) only. Paths derived from home (the DB,
    logs, config file, ...) follow whatever KOSPEX_HOME resolves to.

    Nothing here writes to os.environ. See docs/configuration.md.

    Attributes:
        home: Path to KOSPEX_HOME directory (default: ~/kospex)
        code_dir: Path to KOSPEX_CODE directory (default: ~/code)
        db_path: Path to SQLite database file
        duckdb_path: Path to DuckDB database file
        logs_dir: Path to logs directory
        config_file: Path to kospex.env config file
        auth_file: Path to kospex.auth.env (kweb secrets)
        krunner_dir: Path to krunner directory
    """

    _instance: Optional['HabitatConfig'] = None
    _lock = threading.Lock()

    # Default configuration values
    DEFAULTS: Dict[str, str] = {
        'KOSPEX_HOME': '~/kospex',
        'KOSPEX_CODE': '~/code',
        'KOSPEX_DB_FILENAME': 'kospex.db',
        'KOSPEX_DUCKDB_FILENAME': 'kospex-git.duckdb',
        'KOSPEX_CONFIG_FILENAME': 'kospex.env',
        'KOSPEX_LOGS_DIRNAME': 'logs',
        'KOSPEX_KRUNNER_DIRNAME': 'krunner',
        'KOSPEX_STAGING_DIRNAME': '_sync-staging',
        'KOSPEX_ASSESSMENTS_DIRNAME': 'assessments',
        'KOSPEX_DEPS_ENRICH': 'true',
    }

    # Accepted spellings for an on/off setting. Anything else is refused rather
    # than guessed: for KOSPEX_DEPS_ENRICH one wrong guess sends package names to
    # third parties and the other silently drops the advisory data.
    # Settings that locate kospex.env, so kospex.env cannot set them.
    _ENV_ONLY = frozenset({'KOSPEX_HOME', 'KOSPEX_CONFIG'})

    # Path settings resolved here. KospexUtils.load_config() does not copy
    # these from kospex.env into os.environ: this class reads the file itself,
    # and an exported copy would make a kospex.env value look like an
    # environment one (and outrank a later change to the file).
    PATH_SETTINGS = frozenset({
        'KOSPEX_HOME', 'KOSPEX_CONFIG', 'KOSPEX_CODE', 'KOSPEX_DB',
        'KOSPEX_DUCKDB', 'KOSPEX_LOGS', 'KOSPEX_KRUNNER', 'KOSPEX_STAGING',
        'KOSPEX_ASSESSMENTS',
    })

    _TRUE_VALUES = frozenset({'true', '1', 'yes', 'on'})
    _FALSE_VALUES = frozenset({'false', '0', 'no', 'off'})

    def __init__(self) -> None:
        """Initialize HabitatConfig.

        Note: Use get_instance() instead of direct instantiation.
        """
        self._config_loaded = False
        self._config_values: Dict[str, str] = {}
        self._overrides: Dict[str, Any] = {}

    @classmethod
    def get_instance(cls) -> 'HabitatConfig':
        """Get the singleton instance of HabitatConfig.

        Returns:
            The HabitatConfig singleton instance.

        Thread-safe implementation using double-checked locking.
        """
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    @classmethod
    def reset_instance(cls) -> None:
        """Reset the singleton instance.

        This method is primarily for testing purposes to ensure
        test isolation. It clears the singleton instance so a fresh
        one will be created on next access.
        """
        with cls._lock:
            cls._instance = None

    def _get_value(self, key: str) -> str:
        """Get a configuration value following the precedence rules.

        Precedence (highest to lowest):
            1. Test overrides (if set via with_overrides)
            2. Environment variables
            3. Config file values
            4. Default values

        Args:
            key: The configuration key to look up.

        Returns:
            The configuration value as a string.
        """
        # Check overrides first (for testing)
        if key in self._overrides:
            return self._overrides[key]

        # Check environment variables
        env_value = os.getenv(key)
        if env_value is not None:
            return env_value

        # Lazy load config file if not yet loaded
        if not self._config_loaded:
            self._load_config_file()

        # Check config file values
        if key in self._config_values:
            return self._config_values[key]

        # Return default
        return self.DEFAULTS.get(key, '')

    def _load_config_file(self) -> None:
        """Load configuration from the kospex.env file.

        Parsed by read_env_file() (python-dotenv). The config file is
        loaded lazily on first access to any config value.
        """
        self._config_loaded = True
        config_path = self._get_config_file_path()

        if not config_path.exists():
            return

        try:
            self._config_values = read_env_file(config_path)
        except (IOError, OSError, UnicodeDecodeError):
            # If we can't read the config file, just continue with defaults
            pass

    def _get_config_file_path(self) -> Path:
        """Get the path to the config file without triggering config load.

        This is needed to avoid infinite recursion when loading the config file.
        """
        # Check override first
        if 'KOSPEX_CONFIG' in self._overrides:
            return Path(self._overrides['KOSPEX_CONFIG']).expanduser()

        # Check environment
        env_config = os.getenv('KOSPEX_CONFIG')
        if env_config:
            return Path(env_config).expanduser()

        # Build from home path
        home_override = self._overrides.get('KOSPEX_HOME')
        if home_override:
            home = Path(home_override).expanduser()
        else:
            home_env = os.getenv('KOSPEX_HOME')
            home = Path(home_env).expanduser() if home_env else Path(self.DEFAULTS['KOSPEX_HOME']).expanduser()

        return home / self.DEFAULTS['KOSPEX_CONFIG_FILENAME']

    def _path_setting(self, key: str) -> Optional[Path]:
        """An explicitly configured path: override, environment, then kospex.env.

        None when the setting is not configured anywhere (or is empty), so the
        caller falls back to its home-derived default.
        """
        value = self._overrides.get(key) or os.getenv(key)
        if not value:
            if not self._config_loaded:
                self._load_config_file()
            value = self._config_values.get(key)
        return Path(value).expanduser() if value else None

    def setting(self, key: str) -> Optional[str]:
        """A plain setting's value: override, environment, then kospex.env.

        For settings read where they are used (e.g. KOSPEX_LOG_LEVEL) rather
        than through a property. None when unset or empty everywhere. Not for
        KOSPEX_HOME / KOSPEX_CONFIG, which kospex.env cannot set.
        """
        value = self._overrides.get(key) or os.getenv(key)
        if not value and key not in self._ENV_ONLY:
            if not self._config_loaded:
                self._load_config_file()
            value = self._config_values.get(key)
        return value or None

    def source(self, key: str) -> str:
        """Where a setting's value comes from.

        Returns 'override', 'environment', 'kospex.env' or 'default'.
        KOSPEX_HOME and KOSPEX_CONFIG are never 'kospex.env'.
        """
        if self._overrides.get(key):
            return 'override'
        if os.getenv(key):
            return 'environment'
        if key not in self._ENV_ONLY:
            if not self._config_loaded:
                self._load_config_file()
            if self._config_values.get(key):
                return 'kospex.env'
        return 'default'

    def reload(self) -> None:
        """Reload configuration from the config file.

        Call this method to pick up changes to the config file
        or environment variables.
        """
        self._config_loaded = False
        self._config_values = {}

    @contextmanager
    def with_overrides(self, **overrides):
        """Context manager for temporarily overriding configuration values.

        This is primarily useful for testing to set specific configuration
        values without modifying environment variables or config files.

        Args:
            **overrides: Key-value pairs to override.

        Yields:
            The HabitatConfig instance with overrides applied.

        Example:
            with config.with_overrides(KOSPEX_HOME='/tmp/test'):
                assert str(config.home) == '/tmp/test'
        """
        old_overrides = self._overrides.copy()
        old_loaded = self._config_loaded
        old_values = self._config_values.copy()

        try:
            self._overrides.update(overrides)
            # Reset config loading to pick up new paths
            self._config_loaded = False
            self._config_values = {}
            yield self
        finally:
            self._overrides = old_overrides
            self._config_loaded = old_loaded
            self._config_values = old_values

    # =========================================================================
    # Path Properties
    # =========================================================================

    @property
    def home(self) -> Path:
        """Path to KOSPEX_HOME directory.

        Default: ~/kospex
        Override: Set the KOSPEX_HOME environment variable. kospex.env cannot
        set it, because kospex.env is found through it.
        """
        value = self._overrides.get('KOSPEX_HOME') or os.getenv('KOSPEX_HOME')
        return Path(value or self.DEFAULTS['KOSPEX_HOME']).expanduser()

    @property
    def code_dir(self) -> Path:
        """Path to KOSPEX_CODE directory for git repositories.

        Default: ~/code
        Override: Set KOSPEX_CODE environment variable or in config file.
        """
        return Path(self._get_value('KOSPEX_CODE')).expanduser()

    @property
    def db_path(self) -> Path:
        """Path to SQLite database file.

        Default: ~/kospex/kospex.db
        Override: KOSPEX_DB in the environment or kospex.env.
        """
        return self._path_setting('KOSPEX_DB') or self.home / self._get_value('KOSPEX_DB_FILENAME')

    @property
    def duckdb_path(self) -> Path:
        """Path to DuckDB database file.

        Default: ~/kospex/kospex-git.duckdb
        Override: KOSPEX_DUCKDB in the environment or kospex.env.
        """
        return self._path_setting('KOSPEX_DUCKDB') or self.home / self._get_value('KOSPEX_DUCKDB_FILENAME')

    @property
    def logs_dir(self) -> Path:
        """Path to logs directory.

        Default: ~/kospex/logs
        Override: KOSPEX_LOGS in the environment or kospex.env.
        """
        return self._path_setting('KOSPEX_LOGS') or self.home / self._get_value('KOSPEX_LOGS_DIRNAME')

    @property
    def config_file(self) -> Path:
        """Path to kospex.env configuration file.

        Default: ~/kospex/kospex.env
        Override: Set KOSPEX_CONFIG environment variable.
        """
        return self._get_config_file_path()

    @property
    def auth_file(self) -> Path:
        """Path to kospex.auth.env, which holds kweb's authentication secrets.

        Always KOSPEX_HOME/kospex.auth.env.
        """
        return self.home / AUTH_FILE_NAME

    @property
    def krunner_dir(self) -> Path:
        """Path to krunner directory for batch processing.

        Default: ~/kospex/krunner
        Override: KOSPEX_KRUNNER in the environment or kospex.env.
        """
        return self._path_setting('KOSPEX_KRUNNER') or self.home / self._get_value('KOSPEX_KRUNNER_DIRNAME')

    @property
    def staging_dir(self) -> Path:
        """Path to sync staging directory under KOSPEX_CODE.

        Default: ~/code/_sync-staging
        Override: KOSPEX_STAGING in the environment or kospex.env.

        This directory is used for temporary storage during repository
        synchronization operations.
        """
        return self._path_setting('KOSPEX_STAGING') or self.code_dir / self._get_value('KOSPEX_STAGING_DIRNAME')

    @property
    def assessments_dir(self) -> Path:
        """Path to assessments directory for assessment outputs.

        Default: ~/kospex/assessments
        Override: KOSPEX_ASSESSMENTS in the environment or kospex.env.
        """
        return self._path_setting('KOSPEX_ASSESSMENTS') or self.home / self._get_value('KOSPEX_ASSESSMENTS_DIRNAME')

    @property
    def deps_enrich(self) -> bool:
        """Whether dependency scans look packages up (deps.dev, PyPI).

        False means `kospex sca` and `krunner osi` parse dependency files and
        save the rows without contacting anything; the rows are recorded as not
        checked. A command's -enrich / -no-enrich flag overrides this.

        Default: true
        Override: KOSPEX_DEPS_ENRICH in the environment or kospex.env.

        Raises:
            ValueError: the value is not a recognised true/false spelling.
        """
        raw = self._get_value('KOSPEX_DEPS_ENRICH')
        value = str(raw).strip().lower()
        if value in self._TRUE_VALUES:
            return True
        if value in self._FALSE_VALUES:
            return False
        raise ValueError(
            f"KOSPEX_DEPS_ENRICH={raw!r} is not a recognised value; "
            "use true or false")

    @property
    def deps_private(self) -> 'PrivatePackages':
        """Package names dependency scans never look up, whatever -enrich says.

        KOSPEX_DEPS_PRIVATE (environment, then kospex.env) lists
        `ecosystem:prefix` entries, e.g. `maven:com.example,go:github.com/example`;
        GOPRIVATE is honoured for Go modules, from the process environment
        only (not a value saved with `go env -w`). See kospex.private_packages.

        Default: none
        Raises:
            ValueError: an entry is malformed or names an unsupported ecosystem.
        """
        from kospex.private_packages import private_packages
        return private_packages(self._get_value('KOSPEX_DEPS_PRIVATE'),
                                os.getenv('GOPRIVATE'))

    # =========================================================================
    # Validation and Directory Management
    # =========================================================================

    def validate(self) -> Dict[str, Any]:
        """Validate the kospex habitat configuration.

        Checks that required directories exist and are accessible.

        Returns:
            Dict containing validation results with keys:
                - valid: bool indicating overall validity
                - home_exists: bool
                - home_writable: bool
                - code_dir_exists: bool
                - code_dir_readable: bool
                - logs_dir_exists: bool
                - config_file_exists: bool
                - staging_dir_exists: bool
                - staging_dir_writable: bool
                - errors: list of error messages
                - warnings: list of warning messages
        """
        result = {
            'valid': True,
            'home_exists': False,
            'home_writable': False,
            'code_dir_exists': False,
            'code_dir_readable': False,
            'logs_dir_exists': False,
            'config_file_exists': False,
            'staging_dir_exists': False,
            'staging_dir_writable': False,
            'assessments_dir_exists': False,
            'errors': [],
            'warnings': [],
        }

        # Check home directory
        if self.home.exists():
            result['home_exists'] = True
            if os.access(self.home, os.W_OK):
                result['home_writable'] = True
            else:
                result['errors'].append(f"KOSPEX_HOME '{self.home}' is not writable")
                result['valid'] = False
        else:
            result['errors'].append(f"KOSPEX_HOME '{self.home}' does not exist")
            result['valid'] = False

        # Check code directory
        if self.code_dir.exists():
            result['code_dir_exists'] = True
            if os.access(self.code_dir, os.R_OK):
                result['code_dir_readable'] = True
            else:
                result['warnings'].append(f"KOSPEX_CODE '{self.code_dir}' is not readable")
        else:
            result['warnings'].append(f"KOSPEX_CODE '{self.code_dir}' does not exist")

        # Check logs directory
        if self.logs_dir.exists():
            result['logs_dir_exists'] = True
        else:
            result['warnings'].append(f"Logs directory '{self.logs_dir}' does not exist")

        # Check config file
        if self.config_file.exists():
            result['config_file_exists'] = True

        # Check staging directory
        if self.staging_dir.exists():
            result['staging_dir_exists'] = True
            if os.access(self.staging_dir, os.W_OK):
                result['staging_dir_writable'] = True
            else:
                result['warnings'].append(f"Staging directory '{self.staging_dir}' is not writable")
        # Note: staging_dir not existing is not a warning - it's created on demand

        # Check assessments directory
        if self.assessments_dir.exists():
            result['assessments_dir_exists'] = True
        else:
            result['warnings'].append(f"Assessments directory '{self.assessments_dir}' does not exist")

        return result

    def ensure_directories(self, create_config: bool = True, verbose: bool = False) -> Dict[str, Any]:
        """Ensure all required directories exist.

        Creates KOSPEX_HOME and logs directories if they don't exist.
        Optionally creates a default config file.

        Args:
            create_config: If True, create a default kospex.env if it doesn't exist.
            verbose: If True, print status messages.

        Returns:
            Dict with keys:
                - created: list of paths that were created
                - already_existed: list of paths that already existed
                - errors: list of error messages
        """
        result = {
            'created': [],
            'already_existed': [],
            'errors': [],
        }

        # Create home directory
        try:
            if not self.home.exists():
                self.home.mkdir(parents=True, mode=0o750)
                result['created'].append(str(self.home))
                if verbose:
                    print(f"✓ Created KOSPEX_HOME: {self.home}")
            else:
                result['already_existed'].append(str(self.home))
        except OSError as e:
            result['errors'].append(f"Failed to create KOSPEX_HOME: {e}")

        # Create logs directory
        try:
            if not self.logs_dir.exists():
                self.logs_dir.mkdir(parents=True, mode=0o750)
                result['created'].append(str(self.logs_dir))
                if verbose:
                    print(f"✓ Created logs directory: {self.logs_dir}")
            else:
                result['already_existed'].append(str(self.logs_dir))
        except OSError as e:
            result['errors'].append(f"Failed to create logs directory: {e}")

        # Create krunner directory
        try:
            if not self.krunner_dir.exists():
                self.krunner_dir.mkdir(parents=True, mode=0o750)
                result['created'].append(str(self.krunner_dir))
                if verbose:
                    print(f"✓ Created krunner directory: {self.krunner_dir}")
            else:
                result['already_existed'].append(str(self.krunner_dir))
        except OSError as e:
            result['errors'].append(f"Failed to create krunner directory: {e}")

        # Create assessments directory
        try:
            if not self.assessments_dir.exists():
                self.assessments_dir.mkdir(parents=True, mode=0o750)
                result['created'].append(str(self.assessments_dir))
                if verbose:
                    print(f"✓ Created assessments directory: {self.assessments_dir}")
            else:
                result['already_existed'].append(str(self.assessments_dir))
        except OSError as e:
            result['errors'].append(f"Failed to create assessments directory: {e}")

        # Create default config file
        if create_config and not self.config_file.exists():
            try:
                default_config = """# Kospex Configuration
# Uncomment and modify settings as needed

# KOSPEX_CODE=~/code
# KOSPEX_DB=~/kospex/kospex.db
# KOSPEX_LOGS=~/kospex/logs

# Look dependencies up on deps.dev and PyPI during kospex sca / krunner osi.
# false = parse and save only, nothing is sent (override with -enrich).
# KOSPEX_DEPS_ENRICH=true

# Package name prefixes that are never looked up, even with -enrich
# (ecosystem:prefix, comma-separated; maven covers Gradle; GOPRIVATE is also read).
# KOSPEX_DEPS_PRIVATE=maven:com.example,go:github.com/example
"""
                self.config_file.write_text(default_config)
                result['created'].append(str(self.config_file))
                if verbose:
                    print(f"✓ Created config file: {self.config_file}")
            except OSError as e:
                result['errors'].append(f"Failed to create config file: {e}")

        return result

    def ensure_staging_dir(self, verbose: bool = False) -> Dict[str, Any]:
        """Ensure the staging directory exists and is writable.

        Creates the staging directory if it doesn't exist. The parent
        directory (code_dir / KOSPEX_CODE) must already exist.

        Args:
            verbose: If True, print status messages.

        Returns:
            Dict with keys:
                - created: bool indicating if directory was created
                - already_existed: bool indicating if directory already existed
                - writable: bool indicating if directory is writable
                - path: Path to the staging directory
                - errors: list of error messages

        Raises:
            FileNotFoundError: If code_dir doesn't exist.
        """
        result = {
            'created': False,
            'already_existed': False,
            'writable': False,
            'path': self.staging_dir,
            'errors': [],
        }

        # Check that code_dir exists first
        if not self.code_dir.exists():
            raise FileNotFoundError(
                f"Base directory does not exist: {self.code_dir}"
            )

        # Create staging directory if needed
        try:
            if self.staging_dir.exists():
                result['already_existed'] = True
                if verbose:
                    print(f"✓ Staging directory already exists: {self.staging_dir}")
            else:
                self.staging_dir.mkdir(parents=False, mode=0o750)
                result['created'] = True
                if verbose:
                    print(f"✓ Created staging directory: {self.staging_dir}")
        except PermissionError as e:
            result['errors'].append(f"Permission denied creating staging directory: {e}")
            return result
        except OSError as e:
            result['errors'].append(f"Failed to create staging directory: {e}")
            return result

        # Check writability
        if os.access(self.staging_dir, os.W_OK):
            result['writable'] = True
        else:
            result['errors'].append(f"Staging directory is not writable: {self.staging_dir}")

        return result

    def is_staging_dir_writable(self) -> bool:
        """Check if the staging directory exists and is writable.

        Returns:
            True if staging directory exists and is writable, False otherwise.
        """
        return self.staging_dir.exists() and os.access(self.staging_dir, os.W_OK)

    def get_all_paths(self) -> Dict[str, Path]:
        """Get all configured paths as a dictionary.

        Returns:
            Dict mapping path names to Path objects.
        """
        return {
            'home': self.home,
            'code_dir': self.code_dir,
            'db_path': self.db_path,
            'duckdb_path': self.duckdb_path,
            'logs_dir': self.logs_dir,
            'config_file': self.config_file,
            'krunner_dir': self.krunner_dir,
            'staging_dir': self.staging_dir,
            'assessments_dir': self.assessments_dir,
        }

    def __repr__(self) -> str:
        """Return string representation of HabitatConfig."""
        return (
            f"HabitatConfig("
            f"home={self.home}, "
            f"code_dir={self.code_dir}, "
            f"db_path={self.db_path})"
        )
