"""The real worker (pob/worker.py, the same start and bridge) with three requests more, for the
sceptre tests of tests/test_pob.py: what PoB's weapon type list holds, and a side calculation
that fails halfway. Nothing is written; PoB's files are only read.

    python tests/checked_pob_worker.py --pob <folder> --parent <pid>

- check_types: the types in PoB's list, and the types of one-handed bases missing from it
- check_fail {on}: from now on (or no longer) every side calculation raises an error, after
  noting whether the list held a sceptre at that moment
- check_seen: whether it did in the last failed one, and whether it does now
"""
import sys

from windhover.pob import worker

LUA = r"""
local json = require("dkjson")
local dispatch = windhover_dispatch
local seen
local checks = { }

function checks.check_types()
	local listed, missing, found = { }, { }, { }
	for name in pairs(build.data.weaponTypeInfo) do listed[#listed + 1] = name end
	for _, base in pairs(data.itemBases) do
		local tags = base.tags or { }
		if (tags.onehand or tags.one_hand_weapon) and not build.data.weaponTypeInfo[base.type]
				and not found[base.type] then
			found[base.type] = true
			missing[#missing + 1] = base.type
		end
	end
	return { listed = listed, missing = missing }
end

function checks.check_fail(params)
	local tab = build.calcsTab
	if not params.on then
		tab.GetMiscCalculator = nil      -- the class's own again
		return { }
	end
	local calcFunc, calcBase = tab:GetMiscCalculator()
	tab.GetMiscCalculator = function()
		return function()
			seen = build.data.weaponTypeInfo.Sceptre ~= nil
			error("made to fail")
		end, calcBase
	end
	return { }
end

function checks.check_seen()
	return { during = seen, now = build.data.weaponTypeInfo.Sceptre ~= nil }
end

function windhover_dispatch(text)
	local request = json.decode(text)
	local check = checks[request.method]
	if not check then return dispatch(text) end
	local ok, answer = pcall(check, request.params or { })
	return json.encode(ok and { ok = true, result = answer } or { ok = false, error = tostring(answer) })
end
"""


def start_pob(folder, start=worker.start_pob):
    host, ping = start(folder)
    host.run(LUA, "checks")
    return host, ping


if __name__ == "__main__":
    worker.start_pob = start_pob
    sys.exit(worker.main(sys.argv[1:]))
