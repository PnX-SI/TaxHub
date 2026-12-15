import pytest
import csv
from sqlalchemy import func, select
from pathlib import Path
from click.testing import CliRunner

from apptax.database import db
from apptax.taxonomie.commands.taxref import (
    import_gbif_media,
    import_wikidata_media,
    import_inpn_media,
)
from apptax.taxonomie.commands.taxons_list import taxons_list
from apptax.taxonomie.models import BibListes, Taxref, TMedias, cor_nom_liste


@pytest.mark.usefixtures("client_class", "temporary_transaction")
class TestCommand:
    @pytest.mark.xfail(
        reason="This test may fail due to Wikidata sparql endpoint being down or rate limited."
    )
    def test_import_wikidata(self):

        runner = CliRunner()
        file = Path("apptax/tests/assets/import_wikimedia.csv").absolute()
        #  Import de media de wikidata
        runner.invoke(import_wikidata_media, [str(file)])

        with open(Path("apptax/tests/assets/import_wikimedia.csv"), "r") as f:
            reader = csv.DictReader(f, delimiter=",")
            # test the csv cd_nom imported = cd_nom in liste
            cd_refs = [row["cd_ref"] for row in reader if not row["cd_ref"] == "invalid"]

        medias = db.session.scalars(select(TMedias).where(TMedias.cd_ref.in_(cd_refs))).all()
        # Test if results
        assert medias
        for m in medias:
            # Test if source media is Wikimedia Commons
            assert m.source == "Wikimedia Commons"

    def test_wrong_media_type(self):
        runner = CliRunner()
        file = Path("apptax/tests/assets/import_media.csv").absolute()

        #  Test wrong media_type wikidata
        result = runner.invoke(
            import_wikidata_media,
            [str(file), "--media-type-id", "9999"],
        )
        assert result.exit_code != 0
        assert isinstance(result.exception, SystemExit)
        assert "Invalid media type" in (result.output or "") or "Invalid media type" in str(
            result.exception
        )

        #  Test wrong media_type gbif
        result = runner.invoke(
            import_gbif_media,
            [str(file), "--media-type-id", "9999"],
        )
        assert result.exit_code != 0
        assert isinstance(result.exception, SystemExit)
        assert "Invalid media type" in (result.output or "") or "Invalid media type" in str(
            result.exception
        )

    @pytest.mark.xfail(reason="This test may fail due to INPN API limitation.")
    def test_import_inpn(self):
        runner = CliRunner()
        file = Path("apptax/tests/assets/import_media.csv").absolute()

        #  Test wrong media_type
        result = runner.invoke(
            import_inpn_media,
            [str(file)],
        )
        with open(Path("apptax/tests/assets/import_media.csv"), "r") as f:
            reader = csv.DictReader(f, delimiter=",")
            # test the csv cd_nom imported = cd_nom in liste
            cd_refs = [row["cd_ref"] for row in reader if not row["cd_ref"] == "invalid"]

        medias = db.session.scalars(select(TMedias).where(TMedias.cd_ref.in_(cd_refs))).all()
        # Test if results
        assert medias
        for m in medias:
            # Test if source media is Via GBIF API
            assert m.source == "INPN"

    def test_import_gbif(self):
        runner = CliRunner()
        file = Path("apptax/tests/assets/import_media.csv").absolute()

        #  Test wrong media_type
        result = runner.invoke(
            import_gbif_media,
            [str(file), "--media-type-id", "9999"],
        )
        assert result.exit_code != 0
        assert isinstance(result.exception, SystemExit)
        assert "Invalid media type" in (result.output or "") or "Invalid media type" in str(
            result.exception
        )

        # #  Import des médias depuis l'API gbif
        runner.invoke(import_gbif_media, [str(file)])

        with open(Path("apptax/tests/assets/import_media.csv"), "r") as f:
            reader = csv.DictReader(f, delimiter=",")
            # test the csv cd_nom imported = cd_nom in liste
            cd_refs = [row["cd_ref"] for row in reader if not row["cd_ref"] == "invalid"]

        medias = db.session.scalars(select(TMedias).where(TMedias.cd_ref.in_(cd_refs))).all()
        # Test if results
        assert medias
        for m in medias:
            # Test if source media is Via GBIF API
            assert m.source.endswith("Via GBIF API")


def _count_taxons(id_liste):
    return db.session.scalar(
        select(func.count()).select_from(cor_nom_liste).where(cor_nom_liste.c.id_liste == id_liste)
    )


@pytest.mark.usefixtures("client_class", "temporary_transaction")
class TestTaxonsListCommand:
    def _create(self, runner, code, name):
        return runner.invoke(taxons_list, ["create", "--code", code, "--name", name])

    def test_create_and_list(self):
        runner = CliRunner()
        result = self._create(runner, "TEST_CLI_CREATE", "Liste test CLI create")
        assert result.exit_code == 0, result.output
        id_liste = int(result.output.strip())
        assert db.session.get(BibListes, id_liste).code_liste == "TEST_CLI_CREATE"

        result = runner.invoke(taxons_list, ["list"])
        assert result.exit_code == 0, result.output
        line = next(line for line in result.output.splitlines() if "TEST_CLI_CREATE" in line)
        assert line.split()[0] == str(id_liste)
        assert line.split()[-1] == "0"

    def test_create_duplicate_fails(self):
        runner = CliRunner()
        assert self._create(runner, "TEST_CLI_DUP", "Liste test CLI dup").exit_code == 0

        result = self._create(runner, "TEST_CLI_DUP", "Autre nom")
        assert result.exit_code != 0
        assert "existe déjà" in result.output

        result = self._create(runner, "TEST_CLI_OTHER", "Liste test CLI dup")
        assert result.exit_code != 0
        assert "existe déjà" in result.output

    def test_import_flush_delete(self, tmp_path):
        runner = CliRunner()
        id_liste = int(self._create(runner, "TEST_CLI_IMPORT", "Liste test CLI import").output)
        cd_noms = db.session.scalars(select(Taxref.cd_nom).order_by(Taxref.cd_nom).limit(2)).all()
        csv_file = tmp_path / "cd_nom.csv"
        csv_file.write_text("\n".join(str(cd_nom) for cd_nom in cd_noms) + "\n")

        result = runner.invoke(taxons_list, ["import", str(csv_file), "--id", str(id_liste)])
        assert result.exit_code == 0, result.output
        assert _count_taxons(id_liste) == 2

        # Confirmation refusée : rien n'est supprimé
        result = runner.invoke(taxons_list, ["flush", "--id", str(id_liste)], input="n\n")
        assert result.exit_code != 0
        assert _count_taxons(id_liste) == 2

        result = runner.invoke(taxons_list, ["flush", "--id", str(id_liste), "--yes"])
        assert result.exit_code == 0, result.output
        assert _count_taxons(id_liste) == 0
        assert db.session.get(BibListes, id_liste) is not None

        # Confirmation refusée : la liste est conservée
        result = runner.invoke(taxons_list, ["delete", "--code", "TEST_CLI_IMPORT"], input="n\n")
        assert result.exit_code != 0
        assert db.session.get(BibListes, id_liste) is not None

        result = runner.invoke(taxons_list, ["delete", "--code", "TEST_CLI_IMPORT", "--yes"])
        assert result.exit_code == 0, result.output
        assert db.session.get(BibListes, id_liste) is None

    def test_selector_errors(self, tmp_path):
        runner = CliRunner()
        csv_file = tmp_path / "cd_nom.csv"
        csv_file.write_text("14\n")

        # Aucun sélecteur
        result = runner.invoke(taxons_list, ["import", str(csv_file)])
        assert result.exit_code != 0
        assert "exactement une option" in result.output

        # Deux sélecteurs
        result = runner.invoke(taxons_list, ["flush", "--id", "1", "--code", "100", "--yes"])
        assert result.exit_code != 0
        assert "exactement une option" in result.output

        # Liste inconnue
        result = runner.invoke(taxons_list, ["delete", "--id", "999999", "--yes"])
        assert result.exit_code != 0
        assert "introuvable" in result.output
