# Craftors.ai engineering conventions

- Run from the repository root. Keep Next.js in `app/` and `components/`, and FastAPI, persistence, and engineering in `craftors/`.
- Use millimeters and a right-handed Z-up system in the backend. Use stable project, revision, and component IDs. Convert to Y-up and meters only at the glTF boundary.
- Keep `ProductSpec` and `DesignGraph` versioned. Add bounded tool fields to Pydantic schemas first. Revalidate the whole graph after applying tools.
- Compile CAD in the timed subprocess through the worker. Never treat a provider response or uploaded source as executable application code.
- Keep revisions immutable. Publish the revision and advance the project head together only after compiled artifacts exist. Include the compiler version in cache keys and bump it when output changes.
- All private artifact access passes through an authenticated project and revision check. Keep provider credentials in server environment configuration.
- Document engineering approximations beside their outputs. Keep example dimensions labeled as generic where applicable.
- Run Python tests, TypeScript checking, and Playwright for behavior changes. Validate file contents and solid or mesh properties when changing export paths.

