# shellcheck shell=sh
# What a box runs: the paths box_bundle.sh ships in varic-host.tar.gz. A box's version (one
# VERSION for server and box) is what says "reinstall your boxes". Sourced, never run.
# shellcheck disable=SC2034  # read by the scripts that source this
BOX_CODE_PATHS="infra/scripts/install_host_agent.sh infra/scripts/cli_versions.env infra/scripts/drop_sdk_bundled_cli.sh infra/scripts/varic_cage_egress.sh infra/deploy/varic-cage-egress.service services/host_agent services/setup_engine services/setup_core services/llm_core services/proc_core services/credentials_core services/integrations services/plans_core services/agents_core"
