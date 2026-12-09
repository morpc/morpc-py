import sqlite3

import pandas as pd
import pytest

from morpc.frictionless import load_data


SCHEMA_YAML = """\
fields:
  - name: id
    type: integer
  - name: name
    type: string
"""


def _build_sqlite(dirpath, table="people", include_control=True):
    """Create a SQLite database plus resource/schema sidecars in dirpath. Returns the resource path."""
    dataPath = dirpath / "data.sqlite"
    con = sqlite3.connect(dataPath)
    df = pd.DataFrame({"id": [1, 2], "name": ["alice", "bob"]})
    df.to_sql(table, con, index=False)
    con.close()

    (dirpath / "data.schema.yaml").write_text(SCHEMA_YAML)

    resourceLines = [
        "name: people",
        "type: table",
        "path: data.sqlite",
        "format: sqlite",
        "schema: data.schema.yaml",
    ]
    if include_control:
        resourceLines += ["dialect:", "  sql:", f"    table: {table}"]
    resourcePath = dirpath / "data.resource.yaml"
    resourcePath.write_text("\n".join(resourceLines) + "\n")
    return resourcePath


def test_load_sqlite_with_table_name(tmp_path):
    resourcePath = _build_sqlite(tmp_path, table="people", include_control=False)
    data, resource, schema = load_data(str(resourcePath), tableName="people")
    assert list(data.columns) == ["id", "name"]
    assert data["id"].tolist() == [1, 2]
    assert data["name"].tolist() == ["alice", "bob"]
    assert pd.api.types.is_integer_dtype(data["id"])


def test_load_sqlite_table_name_from_control(tmp_path):
    resourcePath = _build_sqlite(tmp_path, table="people", include_control=True)
    data, resource, schema = load_data(str(resourcePath))
    assert data["name"].tolist() == ["alice", "bob"]


def test_load_sqlite_missing_table_name_raises(tmp_path):
    resourcePath = _build_sqlite(tmp_path, table="people", include_control=False)
    with pytest.raises(RuntimeError):
        load_data(str(resourcePath))


CAMEL_SCHEMA_YAML = """\
fields:
  - name: personId
    type: integer
  - name: fullName
    type: string
"""


def _build_sqlite_camel(dirpath, table="people"):
    """SQLite with lowercase columns plus an extra column, paired with a camelCase schema."""
    dataPath = dirpath / "data.sqlite"
    con = sqlite3.connect(dataPath)
    df = pd.DataFrame({
        "personid": [1, 2],
        "fullname": ["alice", "bob"],
        "extra": ["x", "y"],
    })
    df.to_sql(table, con, index=False)
    con.close()

    (dirpath / "data.schema.yaml").write_text(CAMEL_SCHEMA_YAML)
    resourcePath = dirpath / "data.resource.yaml"
    resourcePath.write_text("\n".join([
        "name: people",
        "type: table",
        "path: data.sqlite",
        "format: sqlite",
        "schema: data.schema.yaml",
    ]) + "\n")
    return resourcePath


def test_load_sqlite_restores_schema_case_and_selects_schema_fields(tmp_path):
    resourcePath = _build_sqlite_camel(tmp_path, table="people")
    data, resource, schema = load_data(str(resourcePath), tableName="people")
    # Only the schema fields are returned, with the schema's camelCase restored.
    assert list(data.columns) == ["personId", "fullName"]
    assert "extra" not in data.columns
    assert data["personId"].tolist() == [1, 2]
    assert data["fullName"].tolist() == ["alice", "bob"]
    assert pd.api.types.is_integer_dtype(data["personId"])


def test_load_sqlite_no_schema_returns_all_columns(tmp_path):
    resourcePath = _build_sqlite_camel(tmp_path, table="people")
    data, resource, schema = load_data(str(resourcePath), tableName="people", useSchema=None)
    # With no schema, all columns are returned as-is.
    assert list(data.columns) == ["personid", "fullname", "extra"]


def test_load_sqlite_schema_field_missing_from_table_raises(tmp_path):
    resourcePath = _build_sqlite_camel(tmp_path, table="people")
    # Schema references a field that does not exist in the SQLite table.
    (tmp_path / "data.schema.yaml").write_text(CAMEL_SCHEMA_YAML + "  - name: missingField\n    type: string\n")
    with pytest.raises(RuntimeError):
        load_data(str(resourcePath), tableName="people")


# --- load_data: spatial SQLite support ---

SPATIAL_SCHEMA_YAML = """\
fields:
  - name: id
    type: integer
"""


def _build_spatial_sqlite_resource(dirpath, table="parcels", geom_column="geom", include_control=True):
    """Create a spatial SQLite database (WKB BLOB geometry) plus resource/schema sidecars. Returns the resource path."""
    from shapely.geometry import Point

    dataPath = dirpath / "data.sqlite"
    con = sqlite3.connect(dataPath)
    con.execute(f'CREATE TABLE "{table}" (id INTEGER, "{geom_column}" BLOB)')
    con.executemany(
        f'INSERT INTO "{table}" (id, "{geom_column}") VALUES (?, ?)',
        [(1, Point(0, 0).wkb), (2, Point(1, 1).wkb)],
    )
    con.commit()
    con.close()

    (dirpath / "data.schema.yaml").write_text(SPATIAL_SCHEMA_YAML)

    resourceLines = [
        "name: parcels",
        "type: table",
        "path: data.sqlite",
        "format: sqlite",
        "schema: data.schema.yaml",
    ]
    if include_control:
        resourceLines += ["dialect:", "  sql:", f"    table: {table}"]
    resourcePath = dirpath / "data.resource.yaml"
    resourcePath.write_text("\n".join(resourceLines) + "\n")
    return resourcePath


def test_load_data_spatial_sqlite_detects_geometry(tmp_path):
    import geopandas as gpd

    resourcePath = _build_spatial_sqlite_resource(tmp_path, table="parcels")
    data, resource, schema = load_data(str(resourcePath))
    assert isinstance(data, gpd.GeoDataFrame)
    # The geometry column is renamed to "geometry" and remains the active geometry.
    assert list(data.columns) == ["id", "geometry"]
    assert data.geometry.name == "geometry"
    assert data["id"].tolist() == [1, 2]
    assert list(data.geometry.geom_type) == ["Point", "Point"]
    assert pd.api.types.is_integer_dtype(data["id"])
    # WKB geometry carries no CRS, so epsg:4326 is assumed on read.
    assert data.crs == "epsg:4326"


def test_load_data_spatial_sqlite_custom_geometry_column(tmp_path):
    import geopandas as gpd

    # A non-default geometry column name is still detected and corrected to "geometry".
    resourcePath = _build_spatial_sqlite_resource(tmp_path, table="parcels", geom_column="shape")
    data, resource, schema = load_data(str(resourcePath), tableName="parcels")
    assert isinstance(data, gpd.GeoDataFrame)
    assert "shape" not in data.columns
    assert data.geometry.name == "geometry"
    assert list(data.geometry.geom_type) == ["Point", "Point"]


def test_load_data_spatial_sqlite_restores_schema_case_and_selects_fields(tmp_path):
    import geopandas as gpd
    from shapely.geometry import Point

    # Spatial SQLite with lowercase columns plus an extra non-schema column, paired with a camelCase schema.
    dataPath = tmp_path / "data.sqlite"
    con = sqlite3.connect(dataPath)
    con.execute('CREATE TABLE "parcels" (personid INTEGER, fullname TEXT, extra TEXT, geom BLOB)')
    con.executemany(
        'INSERT INTO "parcels" (personid, fullname, extra, geom) VALUES (?, ?, ?, ?)',
        [(1, "alice", "x", Point(0, 0).wkb), (2, "bob", "y", Point(1, 1).wkb)],
    )
    con.commit()
    con.close()

    (tmp_path / "data.schema.yaml").write_text(CAMEL_SCHEMA_YAML)
    resourcePath = tmp_path / "data.resource.yaml"
    resourcePath.write_text("\n".join([
        "name: parcels",
        "type: table",
        "path: data.sqlite",
        "format: sqlite",
        "schema: data.schema.yaml",
        "dialect:", "  sql:", "    table: parcels",
    ]) + "\n")

    data, resource, schema = load_data(str(resourcePath))
    assert isinstance(data, gpd.GeoDataFrame)
    # Schema fields restored to camelCase, extra column dropped, geometry retained as "geometry".
    assert list(data.columns) == ["personId", "fullName", "geometry"]
    assert "extra" not in data.columns
    assert data["personId"].tolist() == [1, 2]
    assert data.geometry.name == "geometry"
    assert pd.api.types.is_integer_dtype(data["personId"])


def test_load_data_spatial_sqlite_target_crs(tmp_path):
    resourcePath = _build_spatial_sqlite_resource(tmp_path, table="parcels")
    data, resource, schema = load_data(str(resourcePath), targetCRS="epsg:3735")
    assert data.crs == "epsg:3735"


def test_load_data_nonspatial_sqlite_returns_plain_dataframe(tmp_path):
    import geopandas as gpd

    # A SQLite file with no WKB geometry column must still load as an ordinary DataFrame.
    resourcePath = _build_sqlite(tmp_path, table="people", include_control=True)
    data, resource, schema = load_data(str(resourcePath))
    assert not isinstance(data, gpd.GeoDataFrame)
    assert data["name"].tolist() == ["alice", "bob"]


# --- create_package ---

def test_create_package_writes_created_as_an_iso8601_string(tmp_path):
    import datetime

    import yaml

    from morpc.frictionless import create_package, create_resource

    (tmp_path / "data.csv").write_bytes(b"id,name\r\n1,alice\r\n")
    create_resource(
        "data.csv",
        resourcePath=str(tmp_path / "data.resource.yaml"),
        ignoreSchema=True,
        name="parcels",
        writeResource=True,
    )
    create_package(dir=str(tmp_path), resources=["data.resource.yaml"], name="bundle", version="2026.7.30")

    descriptor = yaml.safe_load((tmp_path / "bundle.package.yaml").read_text())
    # Frictionless passes the value through unchanged, so a datetime would land in the descriptor as
    # one and the Data Package spec requires a string. See #165.
    assert isinstance(descriptor["created"], str)
    datetime.datetime.fromisoformat(descriptor["created"])


def test_create_package_writes_resources_as_inline_descriptors(tmp_path):
    # A Resource loaded from a descriptor path retains that path for lossless round-tripping, so
    # naively embedding it in a Package would serialize back out as a bare filename string rather
    # than an object. That form fails the Data Package schema on reload (each package resource must
    # be an object), so the written package must always carry the full resource descriptor inline.
    import frictionless

    from morpc.frictionless import create_package, create_resource

    (tmp_path / "data.csv").write_bytes(b"id,name\r\n1,alice\r\n")
    create_resource(
        "data.csv",
        resourcePath=str(tmp_path / "data.resource.yaml"),
        ignoreSchema=True,
        name="parcels",
        writeResource=True,
    )
    create_package(dir=str(tmp_path), resources=["data.resource.yaml"], name="bundle", version="2026.7.30")

    # Must round-trip through frictionless.Package() without a "not of type 'object'" schema error.
    reloaded = frictionless.Package(str(tmp_path / "bundle.package.yaml"))
    assert isinstance(reloaded.resources[0].to_dict(), dict)
    assert reloaded.resources[0].name == "parcels"


def test_create_package_accepts_a_resource_object_directly(tmp_path):
    # Passing an already-constructed Resource (never written to its own .resource.yaml) must inline
    # correctly rather than being treated as an inline data source: naively re-wrapping an existing
    # Resource instance with frictionless.Resource(x) mistakes it for an iterable data source and
    # silently produces an empty "memory" resource instead of the real descriptor. See morpc.osm,
    # which builds resources entirely in memory before archiving.
    import frictionless

    from morpc.frictionless import create_package

    resource = frictionless.Resource({"name": "in-memory", "type": "file", "path": "https://example.com/data.json", "format": "json"})
    create_package(dir=str(tmp_path), resources=[resource], name="bundle", version="2026.7.30")

    reloaded = frictionless.Package(str(tmp_path / "bundle.package.yaml"))
    assert len(reloaded.resources) == 1
    assert reloaded.resources[0].name == "in-memory"
    assert reloaded.resources[0].path == "https://example.com/data.json"


# Resources hash CSVs with CRLF line endings, but a git checkout under `* text=auto` hands Linux users
# the same file with LF line endings. Verification must accept a CSV that differs only in line endings.

CSV_CRLF = b"id,name\r\n1,alice\r\n2,bob\r\n"
CSV_LF = CSV_CRLF.replace(b"\r\n", b"\n")


def _md5(content):
    import hashlib

    return hashlib.md5(content).hexdigest()


@pytest.mark.parametrize("recorded, onDisk", [(CSV_CRLF, CSV_LF), (CSV_LF, CSV_CRLF)])
def test_verify_hash_accepts_csv_that_differs_only_in_line_endings(tmp_path, recorded, onDisk):
    import hashlib

    from morpc.frictionless.frictionless import _verify_hash

    path = tmp_path / "data.csv"
    path.write_bytes(onDisk)
    _verify_hash(str(path), _md5(recorded))
    _verify_hash(str(path), "sha256:" + hashlib.sha256(recorded).hexdigest())
    # The file on disk is left alone.
    assert path.read_bytes() == onDisk


def test_verify_hash_rejects_csv_with_different_data(tmp_path):
    from morpc.frictionless.frictionless import _verify_hash

    path = tmp_path / "data.csv"
    path.write_bytes(CSV_LF.replace(b"bob", b"eve"))
    with pytest.raises(RuntimeError):
        _verify_hash(str(path), _md5(CSV_CRLF))


def test_verify_hash_does_not_normalize_line_endings_of_non_csv_files(tmp_path):
    from morpc.frictionless.frictionless import _verify_hash

    path = tmp_path / "data.bin"
    path.write_bytes(CSV_LF)
    with pytest.raises(RuntimeError):
        _verify_hash(str(path), _md5(CSV_CRLF))


def test_verify_hash_handles_crlf_split_across_read_chunks(tmp_path):
    from morpc.frictionless.frictionless import _verify_hash

    # Place the CR as the last byte of the first 1 MiB read and its LF as the first byte of the next.
    crlf = b"a" * (2**20 - 1) + b"\r\n" + b"b\r\n"
    path = tmp_path / "data.csv"
    path.write_bytes(crlf.replace(b"\r\n", b"\n"))
    _verify_hash(str(path), _md5(crlf))
    path.write_bytes(crlf)
    _verify_hash(str(path), _md5(crlf.replace(b"\r\n", b"\n")))


# pandas on Windows ends records with CRLF but writes a line break inside a quoted value as-is, and git
# then turns every CRLF into LF. Only the record ends should be restored to CRLF.
@pytest.mark.parametrize("note", [b"line one\nline two", b'say ""hi""\nbye', b"x" * 2**20 + b"\nend"],
                         ids=["simple", "escaped-quotes", "spans-read-chunks"])
def test_verify_hash_accepts_csv_with_line_break_inside_quoted_value(tmp_path, note):
    from morpc.frictionless.frictionless import _verify_hash

    recorded = b'id,note\r\n1,"' + note + b'"\r\n2,plain\r\n'
    path = tmp_path / "data.csv"
    path.write_bytes(recorded.replace(b"\r\n", b"\n"))
    _verify_hash(str(path), _md5(recorded))


def _write_crlf_resource(tmp_path):
    from morpc.frictionless import create_resource

    (tmp_path / "data.schema.yaml").write_text(SCHEMA_YAML)
    (tmp_path / "data.csv").write_bytes(CSV_CRLF)
    create_resource(
        "data.csv",
        resourcePath=str(tmp_path / "data.resource.yaml"),
        schemaPath="data.schema.yaml",
        name="people",
        writeResource=True,
    )
    return tmp_path / "data.resource.yaml"


def test_validate_resource_accepts_csv_that_differs_only_in_line_endings(tmp_path):
    from morpc.frictionless import validate_resource

    resourcePath = _write_crlf_resource(tmp_path)
    (tmp_path / "data.csv").write_bytes(CSV_LF)
    assert validate_resource(str(resourcePath))


def test_validate_resource_rejects_csv_with_different_data(tmp_path):
    from morpc.frictionless import validate_resource

    resourcePath = _write_crlf_resource(tmp_path)
    (tmp_path / "data.csv").write_bytes(CSV_LF.replace(b"bob", b"eve"))
    assert not validate_resource(str(resourcePath))


# --- yearmonth ---

YEARMONTH_SCHEMA = {"fields": [{"name": "id", "type": "integer"}, {"name": "month", "type": "yearmonth"}]}


def test_cast_field_types_yearmonth_is_monthly_period():
    import frictionless
    from morpc.frictionless import cast_field_types

    df = pd.DataFrame({"id": [1, 2, 3], "month": ["2024-01", "2024-12", None]})
    out = cast_field_types(df, frictionless.Schema.from_descriptor(YEARMONTH_SCHEMA))

    assert out["month"].dtype == pd.PeriodDtype("M")
    assert list(out["month"][:2]) == [pd.Period("2024-01", "M"), pd.Period("2024-12", "M")]
    assert pd.isna(out["month"][2])


def test_add_missing_fields_adds_yearmonth_as_period():
    import frictionless
    from morpc.frictionless import add_missing_fields

    df = pd.DataFrame({"id": [1, 2]})
    out = add_missing_fields(df, frictionless.Schema.from_descriptor(YEARMONTH_SCHEMA))

    assert out["month"].dtype == pd.PeriodDtype("M")
    assert out["month"].isna().all()


def test_load_data_csv_with_yearmonth_round_trips(tmp_path):
    import yaml

    (tmp_path / "data.csv").write_text("id,month\n1,2024-01\n2,2024-12\n")
    (tmp_path / "data.schema.yaml").write_text(yaml.safe_dump(YEARMONTH_SCHEMA))
    (tmp_path / "data.resource.yaml").write_text(
        "name: months\ntype: table\npath: data.csv\nformat: csv\nschema: data.schema.yaml\n"
    )

    data, _, _ = load_data(str(tmp_path / "data.resource.yaml"), validate=True)

    assert data["month"].dtype == pd.PeriodDtype("M")
    data.to_csv(tmp_path / "out.csv", index=False)
    assert (tmp_path / "out.csv").read_text() == (tmp_path / "data.csv").read_text()


# --- geopoint ---

@pytest.mark.parametrize("fmt, value", [
    ("default", "-83.0, 39.96"),
    ("array", "[-83.0, 39.96]"),
    ("object", '{"lon": -83.0, "lat": 39.96}'),
])
def test_cast_field_types_geopoint_is_lon_lat_point(fmt, value):
    import frictionless
    import shapely
    from morpc.frictionless import cast_field_types

    schema = frictionless.Schema.from_descriptor({"fields": [{"name": "g", "type": "geopoint", "format": fmt}]})
    out = cast_field_types(pd.DataFrame({"g": [value, None]}), schema)

    assert out["g"][0] == shapely.Point(-83.0, 39.96)
    assert out["g"][1] is None


def test_cast_field_types_geopoint_invalid_value_raises():
    import frictionless
    from morpc.frictionless import cast_field_types

    schema = frictionless.Schema.from_descriptor({"fields": [{"name": "g", "type": "geopoint"}]})
    with pytest.raises(ValueError):
        cast_field_types(pd.DataFrame({"g": ["not a point"]}), schema)


def test_load_data_csv_with_geopoint(tmp_path):
    import shapely

    (tmp_path / "data.csv").write_text('id,g\n1,"-83.0, 39.96"\n2,\n')
    (tmp_path / "data.schema.yaml").write_text(
        "fields:\n  - name: id\n    type: integer\n  - name: g\n    type: geopoint\n"
    )
    (tmp_path / "data.resource.yaml").write_text(
        "name: points\ntype: table\npath: data.csv\nformat: csv\nschema: data.schema.yaml\n"
    )

    data, _, _ = load_data(str(tmp_path / "data.resource.yaml"), validate=True)

    assert data["g"][0] == shapely.Point(-83.0, 39.96)
    assert data["g"][1] is None


def test_add_missing_fields_adds_geopoint_as_nulls():
    import frictionless
    from morpc.frictionless import add_missing_fields

    schema = frictionless.Schema.from_descriptor({"fields": [{"name": "id", "type": "integer"}, {"name": "g", "type": "geopoint"}]})
    out = add_missing_fields(pd.DataFrame({"id": [1, 2]}), schema)

    assert out["g"].isna().all()


# --- year ---

YEAR_SCHEMA = {"fields": [{"name": "id", "type": "integer"}, {"name": "y", "type": "year"}]}


@pytest.mark.parametrize("values", [["2024", None], [2024, None], [2024.0, float("nan")]])
def test_cast_field_types_year_is_nullable_int(values):
    import frictionless
    from morpc.frictionless import cast_field_types

    out = cast_field_types(pd.DataFrame({"id": [1, 2], "y": values}), frictionless.Schema.from_descriptor(YEAR_SCHEMA))

    assert out["y"].dtype == "Int64"
    assert out["y"][0] == 2024
    assert pd.isna(out["y"][1])


def test_add_missing_fields_adds_year_as_nullable_int():
    import frictionless
    from morpc.frictionless import add_missing_fields

    out = add_missing_fields(pd.DataFrame({"id": [1, 2]}), frictionless.Schema.from_descriptor(YEAR_SCHEMA))

    assert out["y"].dtype == "Int64"
    assert out["y"].isna().all()
