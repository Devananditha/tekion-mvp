# Vehicle asset pipeline

This folder rebuilds `frontend/public/models/supra_a80_v1.glb` and `backend/data/vehicle_assets/supra_a80_v1.manifest.json` from the source model.

1. Download "Toyota Supra MK4 A80" by temich (CC BY-NC 4.0, https://sketchfab.com/temich_) as glTF binary and save it here as `supra_src.glb`.
2. Install the Python dependencies: `pip install trimesh numpy scipy`.
3. Run `python build_asset.py`. It writes `supra_a80_v1.raw.glb` (one node per component or context layer) and the manifest. The manifest holds assemblies, anchors, explode vectors, camera framing, operation codes and the licence.
4. Compress the model:

   ```bash
   npx @gltf-transform/cli weld supra_a80_v1.raw.glb w.glb
   npx @gltf-transform/cli meshopt w.glb supra_a80_v1.glb --level medium
   ```

5. Copy the outputs to `frontend/public/models/` and `backend/data/vehicle_assets/`.
6. Run `pytest tests/integration/test_hub_api.py -k manifest`. It checks that every manifest node exists in the GLB and that every binding the generator emits names a real component.

Notes:

- Engine-bay groupings come from `engine_clusters.json` (k-means over the source pieces, reviewed in renders).
- Brake pads are authored, simplified geometry because the source model has none; the manifest marks them `geometry_source: authored_by_pravex_simplified`.
- The source model is not redistributed here; see its licence.
