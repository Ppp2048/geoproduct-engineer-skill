use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use serde_json::Value;

#[derive(Debug, PartialEq)]
pub struct Summary {
    pub features: usize,
    pub positions: usize,
    pub bounds: Option<[f64; 4]>,
}

fn coordinates(value: &Value, depth: usize, summary: &mut Summary) -> Result<(), String> {
    let items = value
        .as_array()
        .filter(|v| !v.is_empty())
        .ok_or("coordinates must be non-empty arrays")?;
    if depth > 0 {
        for item in items {
            coordinates(item, depth - 1, summary)?;
        }
        return Ok(());
    }
    if !(2..=3).contains(&items.len()) {
        return Err("positions require two or three finite numbers".into());
    }
    let numbers = items
        .iter()
        .map(|v| {
            v.as_f64()
                .filter(|x| x.is_finite())
                .ok_or("positions require finite numbers")
        })
        .collect::<Result<Vec<_>, _>>()?;
    let (x, y) = (numbers[0], numbers[1]);
    if !(-180.0..=180.0).contains(&x) || !(-90.0..=90.0).contains(&y) {
        return Err("coordinates outside longitude/latitude range".into());
    }
    summary.positions += 1;
    match &mut summary.bounds {
        Some(b) => {
            b[0] = b[0].min(x);
            b[1] = b[1].min(y);
            b[2] = b[2].max(x);
            b[3] = b[3].max(y);
        }
        None => summary.bounds = Some([x, y, x, y]),
    }
    Ok(())
}

fn geometry(value: &Value, nesting: usize, summary: &mut Summary) -> Result<(), String> {
    if nesting > 64 {
        return Err("geometry collection nesting exceeds 64".into());
    }
    let object = value.as_object().ok_or("geometry must be an object")?;
    let kind = object
        .get("type")
        .and_then(Value::as_str)
        .ok_or("geometry type is missing")?;
    if kind == "GeometryCollection" {
        let children = object
            .get("geometries")
            .and_then(Value::as_array)
            .ok_or("geometries must be an array")?;
        for child in children {
            geometry(child, nesting + 1, summary)?;
        }
        return Ok(());
    }
    let depth = match kind {
        "Point" => 0,
        "MultiPoint" | "LineString" => 1,
        "MultiLineString" | "Polygon" => 2,
        "MultiPolygon" => 3,
        _ => return Err("unknown geometry type".into()),
    };
    coordinates(
        object.get("coordinates").ok_or("coordinates are missing")?,
        depth,
        summary,
    )
}

pub fn summarize_geojson(input: &str) -> Result<Summary, String> {
    let data: Value = serde_json::from_str(input).map_err(|e| format!("invalid JSON: {e}"))?;
    if data.get("type").and_then(Value::as_str) != Some("FeatureCollection") {
        return Err("expected FeatureCollection".into());
    }
    let features = data
        .get("features")
        .and_then(Value::as_array)
        .ok_or("features must be an array")?;
    let mut summary = Summary {
        features: features.len(),
        positions: 0,
        bounds: None,
    };
    for (i, feature) in features.iter().enumerate() {
        if feature.get("type").and_then(Value::as_str) != Some("Feature") {
            return Err(format!("feature {i}: expected Feature"));
        }
        let geom = feature
            .get("geometry")
            .ok_or_else(|| format!("feature {i}: geometry missing"))?;
        if !geom.is_null() {
            geometry(geom, 0, &mut summary).map_err(|e| format!("feature {i}: {e}"))?;
        }
    }
    Ok(summary)
}

#[pyfunction]
fn inspect_geojson(input: &str) -> PyResult<(usize, usize, Option<[f64; 4]>)> {
    let summary = summarize_geojson(input).map_err(PyValueError::new_err)?;
    Ok((summary.features, summary.positions, summary.bounds))
}

#[pymodule]
fn geoproduct_engine(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(inspect_geojson, module)?)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn collection_and_hole_bounds() {
        let input = r#"{"type":"FeatureCollection","features":[{"type":"Feature","geometry":{"type":"GeometryCollection","geometries":[{"type":"Polygon","coordinates":[[[0,0],[4,0],[4,4],[0,0]],[[1,1],[2,1],[1,2],[1,1]]]}]}}]}"#;
        assert_eq!(
            summarize_geojson(input).unwrap(),
            Summary {
                features: 1,
                positions: 8,
                bounds: Some([0., 0., 4., 4.])
            }
        );
    }

    #[test]
    fn invalid_coordinates_are_rejected() {
        for coords in ["[181,0]", "[true,0]", "[]", "[1,2,3,4]"] {
            let input = format!(
                r#"{{"type":"FeatureCollection","features":[{{"type":"Feature","geometry":{{"type":"Point","coordinates":{coords}}}}}]}}"#
            );
            assert!(summarize_geojson(&input).is_err());
        }
    }
}
