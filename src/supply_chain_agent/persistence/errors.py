"""Persistence-specific failure types."""


class PersistenceError(RuntimeError):
    """Base class for database and persistence failures."""


class MigrationError(PersistenceError):
    pass


class MigrationChecksumError(MigrationError):
    pass


class UnsupportedSchemaVersion(MigrationError):
    pass


class PersistenceConflict(PersistenceError):
    pass


class ScopeMismatchError(PersistenceError):
    pass


class PlannerCheckpointConflict(PersistenceConflict):
    pass


class ActionLedgerConflict(PersistenceConflict):
    pass
