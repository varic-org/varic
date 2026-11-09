"""
File classification for codebase-awareness tooling.

Single source of truth shared by the file-tree builder (prompts.py) and the
read_file / grep_code tools (tools.py). Keeping ONE classifier means the tree
can never again advertise a file type the tools refuse to read, or hide one the
tools can happily read — the exact drift that made a React repo's src/ render as
"empty" (tree lacked .jsx) while read_file could open App.jsx fine (tools had
.jsx).

Design: DENYLIST, not whitelist. A whitelist of "known source extensions"
silently blinds the assistant on any stack it didn't enumerate — Java, Ruby, Go,
Rust, PHP, C#, Kotlin, Swift, Vue, Svelte, .mjs, and so on. The file tree then
renders such a repo as empty and the tools reject its files, so the model
concludes "there is no code here." Instead we reject a small set of genuinely
non-text extensions and treat everything else as text, confirmed by a content
sniff: a NUL byte in the file head means binary — the same heuristic git and
ripgrep use.

No Django or API dependencies — fully unit-testable in isolation.

Keep in sync with the orchestrator copy (services/llm_core/runtime/fileclass.py).
"""

from pathlib import Path

# Bytes sampled from the head of a file to decide text-vs-binary.
_SNIFF_BYTES = 8192

# Extensions that are (almost) always binary / non-source. Everything NOT in
# this set is treated as text (subject to the content sniff in looks_like_text).
# Note: text-but-structured formats like .svg (XML) and .csv are deliberately
# NOT here — they are readable and sometimes relevant.
BINARY_EXTENSIONS = frozenset(
    {
        # images
        '.png',
        '.jpg',
        '.jpeg',
        '.gif',
        '.bmp',
        '.ico',
        '.icns',
        '.tif',
        '.tiff',
        '.webp',
        '.heic',
        '.avif',
        # design / office documents (binary containers)
        '.pdf',
        '.psd',
        '.ai',
        '.sketch',
        '.fig',
        '.doc',
        '.docx',
        '.xls',
        '.xlsx',
        '.ppt',
        '.pptx',
        '.odt',
        '.ods',
        '.odp',
        # fonts
        '.woff',
        '.woff2',
        '.ttf',
        '.otf',
        '.eot',
        # audio / video
        '.mp3',
        '.wav',
        '.flac',
        '.ogg',
        '.m4a',
        '.aac',
        '.mp4',
        '.mov',
        '.avi',
        '.mkv',
        '.webm',
        '.wmv',
        '.flv',
        '.m4v',
        # archives
        '.zip',
        '.tar',
        '.gz',
        '.tgz',
        '.bz2',
        '.xz',
        '.zst',
        '.7z',
        '.rar',
        '.jar',
        '.war',
        '.ear',
        # compiled / native artifacts
        '.pyc',
        '.pyo',
        '.class',
        '.o',
        '.obj',
        '.a',
        '.lib',
        '.so',
        '.dylib',
        '.dll',
        '.exe',
        '.wasm',
        '.node',
        '.bin',
        # databases / serialized data
        '.db',
        '.sqlite',
        '.sqlite3',
        '.mdb',
        '.dat',
        '.pickle',
        '.pkl',
        '.npy',
        '.npz',
        '.parquet',
        '.pb',
        # disk images / keystores
        '.dmg',
        '.iso',
        '.img',
        '.keystore',
        '.jks',
    }
)

# Bare filenames that are always OS noise and never shown or read.
NOISE_FILENAMES = frozenset({'.DS_Store', 'Thumbs.db'})


def is_binary_extension(path) -> bool:
    """True if *path*'s extension is a known-binary type (cheap, name-only)."""
    return Path(path).suffix.lower() in BINARY_EXTENSIONS


def should_show_in_tree(path) -> bool:
    """True if *path* should appear in the file tree.

    Name-only decision (no content sniff): the tree lists names, so opening
    every file just to display it would be wasteful. Binary/media/compiled files
    and OS noise are hidden; source in ANY language, configs, and docs are shown.
    """
    p = Path(path)
    if p.name in NOISE_FILENAMES:
        return False
    return not is_binary_extension(p)


def looks_like_text(path) -> bool:
    """True if *path* is a readable text file.

    Denylist + content sniff: reject known-binary extensions and OS noise
    outright, then sample the file head — a NUL byte (or an unreadable file)
    means binary. Unknown extensions and extension-less files (Makefile,
    Procfile, LICENSE, .gitignore) count as text as long as the sniff passes,
    so no language or config format is silently invisible.
    """
    p = Path(path)
    if p.name in NOISE_FILENAMES:
        return False
    if p.suffix.lower() in BINARY_EXTENSIONS:
        return False
    try:
        with open(p, 'rb') as fh:
            chunk = fh.read(_SNIFF_BYTES)
    except OSError:
        return False
    return b'\x00' not in chunk
