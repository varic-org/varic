"""The shell's tools as the model reads them. Split from `shell.py` at the 500-line wall."""

SHELL_TOOLS = (
    {
        'name': 'run',
        'description': (
            'Run one command in the project folder. argv is a list, never a shell '
            'string. Set background=true for anything meant to keep running (a dev '
            'server, a database); then read it with service_log. Returns exit code '
            'and output. Varic classifies every command first and refuses what it '
            'will not run, saying why. Environment variables for this one command go in '
            '`env` (`{"PORT": "3123"}`), never in argv.'
        ),
        'input_schema': {
            'type': 'object',
            'properties': {
                'argv': {'type': 'array', 'items': {'type': 'string'}},
                'cwd': {
                    'type': 'string',
                    'description': 'relative to the project root; default root',
                },
                'background': {'type': 'boolean'},
                'name': {
                    'type': 'string',
                    'description': 'a name for a background service, e.g. "web"',
                },
                'timeout_s': {'type': 'number'},
                'env': {
                    'type': 'object',
                    'additionalProperties': {'type': 'string'},
                    'description': 'environment variables for this command only',
                },
            },
            'required': ['argv'],
        },
    },
    {
        'name': 'service_log',
        'description': 'What a background service has printed so far, and whether it is still alive.',
        'input_schema': {
            'type': 'object',
            'properties': {'name': {'type': 'string'}},
            'required': ['name'],
        },
    },
    {
        'name': 'write_file',
        'description': (
            'Create or overwrite a file inside the project folder, e.g. an .env file. '
            'Refuses any file the repository tracks -- setup never edits source to '
            'get past an error -- and anything outside the project folder.'
        ),
        'input_schema': {
            'type': 'object',
            'properties': {'path': {'type': 'string'}, 'content': {'type': 'string'}},
            'required': ['path', 'content'],
        },
    },
    {
        'name': 'stop_service',
        'description': 'Stop a background service you started.',
        'input_schema': {
            'type': 'object',
            'properties': {'name': {'type': 'string'}},
            'required': ['name'],
        },
    },
)
