"""The only balena identity fields allowed across the guest boundary."""
KEYS = (
    "BALENA_DEVICE_UUID", "BALENA_DEVICE_NAME_AT_INIT", "BALENA_DEVICE_TYPE",
    "BALENA_APP_ID", "BALENA_APP_NAME", "BALENA_SERVICE_NAME", "BALENA_RELEASE_HASH",
)


def context(environment):
    values = {key: environment[key] for key in KEYS if key in environment}
    if any(len(value) > 4096 for value in values.values()):
        raise ValueError("balena identity value exceeds 4096 characters")
    return values
