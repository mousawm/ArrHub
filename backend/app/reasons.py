"""Why something went wrong, in plain words, and what to do about it.

Every app words its problems its own way ("No files found are eligible for import", "TooManyRequests", "exit code 1").
`explain` turns such a message into a reason a person can act on. The app's own words are always kept next to it, and a
message nobody taught ArrHub is passed on as it is: a wrong explanation is worse than none.
"""
from __future__ import annotations

import re
from typing import Any, Iterable, TypedDict

from .redact import mask_secrets


class Reason(TypedDict):
    why: str | None   # plain words; None when only the app's own message is known
    fix: str | None   # what to do about it
    said: str | None  # what the app itself said


# (pattern, why, fix), the most specific first: the first match wins. {app} is the app that reported it.
RULES: list[tuple[str, str, str]] = [
    # ---- importing (Sonarr, Radarr)
    (r"no files found are eligible",
     "{app} found no video it could import when it checked the finished download. The file may not have been in place yet, or {app} can't see that folder.",
     "Scan it. If the file shows up, import it from there. If nothing shows up, {app} can't see the folder: check its download path or remote path mapping."),
    (r"not a valid local path|remote path mapping|(does not exist|doesn't exist) or is(n't| not) accessible|directory does not (appear to )?exist|inaccessible path",
     "{app} can't open the folder the download client reported.",
     "Both must see the files under the same path. If they don't, add a remote path mapping in {app} (Settings → Download clients)."),
    (r"not an? .{0,60}upgrade|not a preferred word upgrade",
     "You already have this in the same or better quality.",
     "Nothing is broken. Take it off the queue, or import it by hand to replace the file you have."),
    (r"already imported", "This file was already imported.", "Take it off the queue."),
    (r"^sample$|file is a sample|is a sample", "It looks like a short sample, not the full video.",
     "Block this release and search for another. If it is the full video, import it by hand."),
    (r"potentially dangerous|executable file", "It contains a file type that can be harmful. That is usually a fake release.",
     "Don't open it. Block this release and search for another."),
    (r"archive file|need to be extracted", "The video is still packed in an archive.", "Extract it in the download folder, then scan it again."),
    (r"still being unpacked|locked file", "The file is still being written or unpacked.", "Wait a few minutes: {app} tries again on its own."),
    (r"tba title|does not have a title", "The episode has no title yet, so {app} waits before it names the file.",
     "It's imported once the title is known. You can also import it by hand now."),
    (r"expected in this release were not imported|missing from the release", "Some of the episodes this release should have were not imported, or aren't in it.",
     "Scan it to see each file and import what's there."),
    (r"title mismatch|matched to (series|movie) by id|automatic import is not possible|manual import required",
     "The release name doesn't clearly match the title, so {app} won't import it without you.", "Check it's the right title, then import it by hand."),
    (r"unexpected considering|was not found in the grabbed release", "The file is for another episode than the one {app} grabbed.",
     "Scan it and pick the right episode, or block this release and search for another."),
    (r"unknown (series|movie)|unable to (parse|identify)|invalid season or episode", "{app} can't tell from the file name what this is.",
     "Import it by hand and pick the title yourself."),
    (r"wasn't grabbed by|not in a category", "It was added to the download client by hand, not by {app}.", "Import it by hand if you want it in your library."),
    # ---- storage
    (r"not enough (free |disk )*space|no space left|disk (is )?full|insufficient (free |disk )*space", "There isn't enough free space on the disk.",
     "Free up some space, then try again."),
    (r"permission denied|access to the path .* is denied|unauthorizedaccess|eacces|read-only file system",
     "{app} isn't allowed to read or write that folder.", "Give the user {app} runs as access to the folder."),
    # ---- torrents
    (r"unregistered torrent|torrent (is )?not (registered|found)|not registered with this tracker|torrent (does not|doesn't) exist|torrent has been (deleted|nuked)",
     "The tracker no longer knows this torrent.", "Remove it and search for another release."),
    (r"stalled", "Nobody who has the file is connected right now.", "Give it some time, or block this release and search for one with more seeders."),
    (r"missing files", "The downloaded files were moved or deleted, or their disk isn't mounted.",
     "Put the files back and recheck it, or remove it and search again."),
    (r"resolve magnet|downloading metadata", "The client hasn't found anyone who can send the torrent's details.",
     "Give it some time, or block this release and search for another."),
    (r"is reporting an error", "The download client stopped it with an error. Usually the disk is full, or the client can't write to the folder.",
     "Check the free space and the save folder, then resume it."),
    # ---- usenet
    (r"cannot be completed|not[ -]complete|missing articles", "Parts of it are no longer on your Usenet servers.",
     "Search for another release. A second Usenet provider as a backup makes this rarer."),
    (r"repair failed|not enough repair blocks", "The download is damaged and there isn't enough repair data to fix it.", "Search for another release."),
    (r"encrypted|passworded|password[- ]protected|requires? a password", "The archive is locked with a password.", "Block this release and search for another."),
    (r"unpack(ing)? failed|unrar|crc error", "The download couldn't be unpacked. It may be damaged.", "Check the free space and retry it, or search for another release."),
    (r"duplicate", "The same download was already added before.", "Remove it, or resume it if you want it again."),
    # ---- Proxmox: "can't lock file … got timeout" is about the lock, not about a slow answer
    (r"is locked|can't lock file|unable to acquire lock|got no lock", "It was busy with another task, such as a backup.", "Wait for that task to finish, then try again."),
    # ---- services that refuse or don't answer (indexers, subtitle providers, translators)
    (r"cloudflare|captcha|flaresolverr", "The site asks for a browser check that apps can't pass.", "Add FlareSolverr in Prowlarr (Settings → Indexers), or turn this indexer off."),
    (r"download ?limit|search ?limit|daily limit", "The daily limit of your account there is used up.", "It works again after the limit resets. A paid account usually has a higher one."),
    (r"insufficient.{0,20}(quota|balance|credit|funds)|payment ?required|billing|exceeded your current quota|\bhttp 402\b", "The account there is out of credit.",
     "Top it up, or choose another service."),
    (r"too ?many ?requests|rate[ -]?limit|throttled|request ?limit|(http|status|error|code|\[)\W{0,3}429", "The service got too many requests and asked to slow down.",
     "Wait: it's tried again later. If it keeps happening, send it less at a time."),
    (r"ip ?address ?blocked|blocked your ip", "The service blocked your IP address for now.", "Wait for the block to end. If you use a VPN, try another server."),
    (r"credentials rejected|invalid (api ?key|credentials|username|password|user)|incorrect api key|api ?key .{0,30}(invalid|missing|required)|authentication ?(error|failed)|unauthori[sz]ed|forbidden|login failed|(http|status|error|code|\[)\W{0,3}40[13]",
     "The login or API key was refused.", "Check the username, password or API key in the settings."),
    (r"configuration ?error", "Its settings are incomplete or wrong.", "Check its settings."),
    (r"model .{0,60}(not found|does not exist)", "The AI model set in {app} doesn't exist.", "Pick another model in the settings."),
    (r"certificate|\bssl\b|\btls\b", "The secure connection failed, usually because of its certificate.", "Check that the address and HTTPS setting are right."),
    (r"name or service not known|name resolution|resolve host|no such host|nodename nor servname|name does not resolve", "Its address can't be found.",
     "Check the address for typing mistakes, and that DNS works on that machine."),
    (r"timed? ?out|timeout|took too long|operation was cancell?ed|taskcancell?ed", "It didn't answer in time.", "It may be busy or down. Try again in a few minutes."),
    (r"service ?unavailable|bad gateway|internal server error|(http|status|error|code|\[)\W{0,3}5\d\d", "The other side has a problem of its own.",
     "This usually passes. Try again later."),
    (r"connection (was )?(refused|reset|failed|error)|connectionerror|unable to (connect|communicate)|unreachable|no route to host|connection attempts failed",
     "It couldn't be reached.", "Check that it's running and that its address and port are right."),
    # ---- Proxmox tasks
    (r"job errors", "One or more guests in this job failed.", "Open the task in Proxmox to see which one."),
    (r"interrupted by signal|unexpected status|aborted", "The task was stopped before it finished.", "Start it again if it wasn't stopped on purpose."),
    (r"^warnings: \d+", "It finished, but with warnings.", "Open the task in Proxmox to read them."),
]
_RULES = [(re.compile(p, re.I), why, fix) for p, why, fix in RULES]
_PATHS = re.compile(r"(?<!\w)(?:[A-Za-z]:)?[/\\][^\s\"']+")  # a file called "Timeout.mkv" says nothing about the problem


def reason(why: str | None, fix: str | None = None, said: str | None = None) -> Reason:
    return {"why": why, "fix": fix, "said": mask_secrets(said)}


def explain(message: Any, app: str = "The app") -> Reason:
    """What this message means. Only `said` is set when ArrHub doesn't know it."""
    said = str(message or "").strip()
    text = _PATHS.sub(" ", said)
    for rx, why, fix in _RULES:
        if rx.search(text):
            return reason(why.format(app=app), fix.format(app=app), said)
    return reason(None, None, said or None)


def explain_all(messages: Iterable[Any], app: str = "The app", limit: int = 5) -> list[Reason]:
    """One reason per different problem: a season pack says the same about every episode."""
    out: list[Reason] = []
    for m in messages:
        if not str(m or "").strip():
            continue
        r = explain(m, app)
        if not any(x["said"] == r["said"] or (r["why"] and x["why"] == r["why"]) for x in out):
            out.append(r)
    return out[:limit]


def short(reasons: list[Reason] | None) -> str:
    """The reasons in one line, for alerts and cards."""
    return " ".join((r["why"] or r["said"] or "").strip() for r in reasons or []).strip()
