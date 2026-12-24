"""Gate layout 2: a program that runs on words it is handed at run time (split from gate_layout2.py)."""
import os

from gate_layout2_base import LAUNCHERS, grant_folder, homes, in_grants, inside, program_of, same, work_folder
from gate_layout2_specs import reads_only
from gate_once import once, reading


CARRIED_REFUSAL = ("specs repo: {program} runs on words {how} hands it that the gate cannot read, and a word of the "
                   "command line names {place} (or it runs in {where}); a program that writes is not given paths that "
                   "way next to the specs repo's .git, the grants or the loop's home.")


def carried_findings(run, folder, whole, specs, how="a command"):
    """Return the refusal for a program that xargs, parallel or a `while read` loop runs on words from its input: they
    are not known, so it is refused when any word of the whole command line names a protected path (a specs repo, its
    .git, the loop's home, the grant folder), or when its folder is in a specs repo or in the loop's home (but not in
    a feature checkout). A program that only reads is not refused."""
    if not run or reads_only(run) or program_of(run) in LAUNCHERS:
        return []
    gits = [os.path.join(place, ".git") for place in specs]
    places = homes()

    def wanted(path):
        """Say whether a resolved path is in a .git folder, a specs repo itself, a loop home, or in the grant folder."""
        return any(inside(path, git) for git in gits) or any(same(path, top) for top in specs) \
            or any(same(path, home) for home in places) or in_grants(path)
    program = program_of(run)
    from gate_layout2 import words_reaching  # read when called: gate_layout2 imports this module
    hit = once(("carried", folder, whole, tuple(specs), reading()), lambda: words_reaching(
        [], whole, folder, wanted, contains=[*gits, grant_folder()]))
    if hit:
        return [CARRIED_REFUSAL.format(program=program, how=how, place=hit[0], where="a protected folder")]
    place = os.path.realpath(folder)
    in_home = any(inside(place, home) for home in places) and not inside(place, work_folder())
    if in_home or any(inside(place, top) for top in specs):
        return [CARRIED_REFUSAL.format(program=program, how=how, place="a protected path", where=place)]
    return []
