import click
import os

from flask.cli import with_appcontext
from sqlalchemy import delete as sa_delete, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import MultipleResultsFound, NoResultFound

from apptax.database import db
from apptax.taxonomie.models import BibListes, cor_nom_liste


def _list_selector_options(func):
    """Options de sélection d'une liste de taxons (exactement une des deux requise)."""
    func = click.option(
        "--code", "code_list", type=str, default=None, help="Code de la liste cible (code_liste)."
    )(func)
    func = click.option(
        "--id", "id_list", type=int, default=None, help="Identifiant de la liste cible."
    )(func)
    return func


def _get_bib_liste(id_list, code_list):
    """Retourne la liste désignée par --id ou --code (une seule des deux options)."""
    if (id_list is None) == (code_list is None):
        raise click.UsageError("Indiquer exactement une option parmi --id et --code.")

    if id_list is not None:
        query = select(BibListes).where(BibListes.id_liste == id_list)
        description = f"id : {id_list}"
    else:
        query = select(BibListes).where(BibListes.code_liste == code_list)
        description = f"code : {code_list}"

    try:
        return db.session.scalars(query).one()
    except NoResultFound:
        raise click.ClickException(f"Liste introuvable ({description}).")
    except MultipleResultsFound:
        raise click.ClickException(f"Plusieurs listes correspondent ({description}), abandon.")


def _count_taxons(id_liste):
    return db.session.scalar(
        select(func.count()).select_from(cor_nom_liste).where(cor_nom_liste.c.id_liste == id_liste)
    )


def _count_module_complements(id_liste):
    """Nombre d'enregistrements gn_monitoring référençant la liste (0 si schéma absent)."""
    if db.session.scalar(text("SELECT to_regclass('gn_monitoring.t_module_complements')")) is None:
        return 0
    return db.session.execute(
        text(
            "SELECT count(*) FROM gn_monitoring.t_module_complements WHERE id_list_taxonomy = :id"
        ),
        {"id": id_liste},
    ).scalar()


@click.group("taxons-list", help="Gérer les listes de taxons (cor_nom_liste).")
def taxons_list():
    pass


@taxons_list.command(
    "import", help="Importer des cd_nom dans une liste à partir d'un fichier CSV."
)
@click.argument("file", type=click.Path(exists=True, dir_okay=False))
@click.option("--delimiter", type=str, default=",", help="Séparateur de colonnes du CSV.")
@click.option(
    "--with-header/--no-header", default=False, help="Ignorer la première ligne du fichier."
)
@_list_selector_options
@with_appcontext
def import_taxons(file, id_list, code_list, delimiter, with_header):
    """
    Importer des cd_nom dans une liste (cor_nom_liste) à partir d'un fichier CSV.
    Le cd_nom doit être dans la première colonne du fichier.
    La liste cible est désignée par --id ou --code (une seule des deux options).
    """
    from werkzeug.datastructures import FileStorage
    from apptax.admin.utils import PopulateBibListeException, populate_bib_liste

    bib_liste = _get_bib_liste(id_list, code_list)

    with open(file, "rb") as stream:
        upload = FileStorage(stream=stream, filename=os.path.basename(file))
        try:
            result = populate_bib_liste(bib_liste.id_liste, delimiter, with_header, upload)
        except PopulateBibListeException as e:
            raise click.ClickException(e.message)

    click.echo(
        "Import terminé : "
        f"{result['inserted_count']} ajouté(s), "
        f"{result['already_in_list_count']} déjà présent(s), "
        f"{result['not_found_count']} introuvable(s), "
        f"{result['rows_read']} ligne(s) lue(s) "
        f"en {result['duration_ms'] / 1000:.2f} s."
    )


@taxons_list.command("list", help="Lister les listes de taxons avec leur nombre de taxons.")
@with_appcontext
def list_taxons():
    rows = db.session.execute(
        select(
            BibListes.id_liste,
            BibListes.code_liste,
            BibListes.nom_liste,
            func.count(cor_nom_liste.c.cd_nom).label("nb_taxons"),
        )
        .outerjoin(cor_nom_liste, cor_nom_liste.c.id_liste == BibListes.id_liste)
        .group_by(BibListes.id_liste)
        .order_by(BibListes.id_liste)
    ).all()

    if not rows:
        click.echo("Aucune liste de taxons.", err=True)
        return

    code_width = max([len("code")] + [len(r.code_liste) for r in rows])
    nom_width = max([len("nom")] + [len(r.nom_liste) for r in rows])
    click.echo(f"{'id':>6}  {'code':<{code_width}}  {'nom':<{nom_width}}  {'taxons':>7}")
    for r in rows:
        click.echo(
            f"{r.id_liste:>6}  {r.code_liste:<{code_width}}  "
            f"{r.nom_liste:<{nom_width}}  {r.nb_taxons:>7}"
        )


@taxons_list.command("create", help="Créer une liste de taxons. Affiche l'identifiant créé.")
@click.option(
    "--code", "code_list", type=str, required=True, help="Code de la liste (code_liste, unique)."
)
@click.option(
    "--name", "name_list", type=str, required=True, help="Nom de la liste (nom_liste, unique)."
)
@click.option("--description", type=str, default=None, help="Description de la liste.")
@with_appcontext
def create_taxons_list(code_list, name_list, description):
    existing = db.session.scalar(select(BibListes).where(BibListes.code_liste == code_list))
    if existing:
        raise click.ClickException(
            f"Une liste avec le code {code_list} existe déjà (id : {existing.id_liste})."
        )
    existing = db.session.scalar(select(BibListes).where(BibListes.nom_liste == name_list))
    if existing:
        raise click.ClickException(
            f"Une liste avec le nom {name_list} existe déjà (id : {existing.id_liste})."
        )

    bib_liste = BibListes(code_liste=code_list, nom_liste=name_list, desc_liste=description)
    db.session.add(bib_liste)
    try:
        db.session.flush()
    except IntegrityError as e:
        db.session.rollback()
        raise click.ClickException(f"Création impossible : {e.orig}")
    db.session.commit()
    click.echo(bib_liste.id_liste)


@taxons_list.command("delete", help="Supprimer une liste de taxons et ses taxons.")
@_list_selector_options
@click.option("--yes", is_flag=True, default=False, help="Ne pas demander de confirmation.")
@with_appcontext
def delete_taxons_list(id_list, code_list, yes):
    bib_liste = _get_bib_liste(id_list, code_list)
    nb_taxons = _count_taxons(bib_liste.id_liste)
    nb_complements = _count_module_complements(bib_liste.id_liste)

    click.echo(
        f"Liste {bib_liste.id_liste} : {bib_liste.code_liste} ({bib_liste.nom_liste}), "
        f"{nb_taxons} taxon(s)."
    )
    if nb_complements:
        click.echo(
            f"Attention : {nb_complements} enregistrement(s) de gn_monitoring.t_module_complements "
            "référencent cette liste ; ils seront supprimés en cascade.",
            err=True,
        )
    if not yes:
        click.confirm("Supprimer cette liste et ses taxons ?", abort=True)

    id_liste = bib_liste.id_liste
    db.session.execute(sa_delete(cor_nom_liste).where(cor_nom_liste.c.id_liste == id_liste))
    db.session.delete(bib_liste)
    db.session.commit()
    click.echo(f"Liste {id_liste} supprimée ({nb_taxons} taxon(s) retiré(s)).")


@taxons_list.command("flush", help="Vider une liste de taxons (la liste est conservée).")
@_list_selector_options
@click.option("--yes", is_flag=True, default=False, help="Ne pas demander de confirmation.")
@with_appcontext
def flush_taxons_list(id_list, code_list, yes):
    bib_liste = _get_bib_liste(id_list, code_list)
    nb_taxons = _count_taxons(bib_liste.id_liste)

    click.echo(
        f"Liste {bib_liste.id_liste} : {bib_liste.code_liste} ({bib_liste.nom_liste}), "
        f"{nb_taxons} taxon(s)."
    )
    if not yes:
        click.confirm("Retirer tous les taxons de cette liste ?", abort=True)

    result = db.session.execute(
        sa_delete(cor_nom_liste).where(cor_nom_liste.c.id_liste == bib_liste.id_liste)
    )
    db.session.commit()
    click.echo(f"{result.rowcount} taxon(s) retiré(s) de la liste {bib_liste.id_liste}.")
