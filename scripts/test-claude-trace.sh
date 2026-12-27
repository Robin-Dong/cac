#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/../src/cmd_check.sh"

curl() {
    [[ "${!#}" == "https://$expected/cdn-cgi/trace" ]] || return 1
    [[ "$*" == *'--proxy http://localhost:9999 --noproxy '* ]] || return 1
    printf '%s\r\n' "h=$origin" "ip=$address" "loc=SG"
}

expected=api.anthropic.com
origin=$expected
address=192.0.2.1
probe() { _claude_trace "$expected" http://localhost:9999; }
[[ "$(probe)" == '192.0.2.1 SG' ]]
origin=claude.ai
if probe; then exit 1; fi
expected=$origin
address=2001:db8::1
[[ "$(probe)" == '2001:db8::1 SG' ]]
address=999.0.0.1
if probe; then exit 1; fi
