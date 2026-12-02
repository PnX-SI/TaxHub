from pathlib import Path

import click
from flask.cli import with_appcontext
from sqlalchemy import select

from apptax.database import db, get_media_thumb_folder
from apptax.taxonomie.filemanager import LocalFileManagerService, remove_dir
from apptax.taxonomie.models import TMedias
from apptax.taxonomie.routestmedias import DEFAULT_THUMBNAIL_SIZE


@click.command(help="Regenerate all media thumbnails and delete the old ones.")
@with_appcontext
def regenerate_thumbnails():
    """Regenerate all the media thumbnails for all known media.

    For each media in database, look on disk for all existing thumbnails and
    note their size. Delete them, then generate new thumbnails.

    This does not remove orphan thumbnails from unknown media. If a media does
    not have any thumbnails though, a new one is created with the default
    thumbnail dimensions.
    """
    thumb_folder = get_media_thumb_folder()
    existing_thumbnails = _list_thumbnails(thumb_folder)
    click.echo(f"{len(existing_thumbnails)} thumbnails found.")

    if not click.confirm("Regenerate?"):
        click.echo("Abort.")
        return

    num_removed = _remove_thumbnails(thumb_folder)
    click.echo(f"{num_removed} old thumbnails deleted.")

    medias = db.session.scalars(select(TMedias)).all()
    file_manager = LocalFileManagerService()
    num_generated = 0
    num_failed = 0
    with click.progressbar(medias, label="Regenerating thumbnails") as medias_iter:
        for media in medias_iter:
            sizes = existing_thumbnails.get(media.id_media)
            # If there is no thumbnail for a media,
            # generate one with the default size.
            if not sizes:
                sizes = {DEFAULT_THUMBNAIL_SIZE}
            for size in sorted(sizes):
                if file_manager.create_thumb(media, tuple(size)):
                    num_generated += 1
                else:
                    num_failed += 1

    click.echo(f"{num_generated} new thumbnails generated.")
    if num_failed:
        click.echo(f"{num_failed} thumbnails could not be generated.", err=True)


def _list_thumbnails(thumb_folder: Path) -> dict[int, set[tuple[int, int]]]:
    """List the thumbnail sizes present on disk for each media."""
    thumbnails = {}
    if not thumb_folder.exists():
        return thumbnails

    # Walk through all the media folders, named after the media ID.
    for media_folder in thumb_folder.iterdir():
        if not media_folder.is_dir():
            continue
        try:
            id_media = int(media_folder.name)
        except ValueError:
            continue

        thumbnails[id_media] = set()
        for thumbnail in media_folder.iterdir():
            if not thumbnail.is_file():
                continue
            size = _parse_thumbnail_size(thumbnail.stem)
            if size is None:
                continue
            thumbnails[id_media].add(size)

    return thumbnails


def _parse_thumbnail_size(filename: str) -> tuple[int, int] | None:
    """Return (width, height) for this filename."""
    width, separator, height = filename.partition("x")
    if not separator:
        return None

    try:
        return int(width), int(height)
    except ValueError:
        return None


def _remove_thumbnails(thumb_folder: Path) -> int:
    """Remove all thumbnail files from the folder."""
    num_removed = 0
    if not thumb_folder.exists():
        return num_removed

    for media_folder in thumb_folder.iterdir():
        if not media_folder.is_dir():
            continue

        try:
            int(media_folder.name)
        except ValueError:
            continue

        num_to_remove = 0
        for path in media_folder.iterdir():
            if not path.is_file():
                continue
            num_to_remove += 1

        remove_dir(str(media_folder))
        num_removed += num_to_remove

    return num_removed
