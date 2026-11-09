from .config import release_version

#: The release this agent was built with: one version for the server, its boxes and the
#: desktop app. Reported to the server as `agent_version`.
VERSION = release_version()
