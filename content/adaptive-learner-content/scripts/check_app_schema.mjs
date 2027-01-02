#!/usr/bin/env node
/**
 * App schema gate: every lesson and every manifest against the schemas of the
 * newest adaptive-learner release.
 *
 * The engine gate (validate_with_engine.mjs) answers "is this content valid
 * for the pinned engine?". A learner does not run the pinned engine, a learner
 * runs an app release, and that release pins an engine of its own. When the
 * pin here is ahead, a lesson can use a field or an enum value the released
 * app does not know yet: it passes every engine gate and the app refuses it
 * (cloze_mode "tiles" and length_justification under app v2.19.0,
 * adaptive-learner-content-template#118). This gate closes that window: it
 * runs the structural check of the app's browser path (ajv, JSON Schema
 * 2020-12) with the schemas the newest release ships.
 *
 * What it does, in this order:
 *   1. reads the newest release of astrapi69/adaptive-learner (GitHub decides
 *      which one that is; drafts and pre-releases never are);
 *   2. fetches schema/lesson.schema.json and schema/content-manifest.schema.json
 *      at that tag;
 *   3. proves that each schema still refuses a field it does not know, since a
 *      schema that accepts anything would turn this gate into a no-op;
 *   4. validates every lesson under sets/, every set manifest and the root
 *      manifest, the same files the engine gate walks;
 *   5. reports the release, each schema's x-schema-version and how many
 *      lessons and manifests it checked.
 *
 * Exit codes: 0 nothing found, 1 at least one file the release rejects,
 * 2 the gate could not check. It fails closed: a release or a schema that
 * cannot be read, parsed or compiled, a repository without a root manifest
 * and listed sets without a single lesson are all 2, never 0.
 *
 * Limits: it checks the newest release only, so an older desktop install is
 * not protected; and a field the release knows is not thereby a field it
 * renders well. It does not replace the engine gate: the semantic rules stay
 * there.
 *
 * Usage:
 *   node scripts/check_app_schema.mjs [repository]                 # CI
 *   node scripts/check_app_schema.mjs . --release v2.19.0          # a named release
 *   node scripts/check_app_schema.mjs . --schema-dir <directory>   # offline
 *
 * Environment:
 *   GITHUB_TOKEN / GH_TOKEN   optional, lifts the rate limit of the release
 *                             lookup; sent to api.github.com and nowhere else
 *   APP_RELEASE_API_URL       the "newest release" endpoint (tests, mirrors)
 *   APP_RAW_BASE_URL          the base the schemas are fetched from
 *
 * Needs ajv and yaml beside the script (`npm install ajv yaml`, as the
 * workflow and `make app-schema` do); the engine installs the same ajv range.
 */
import { existsSync, readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative, sep } from "node:path";
import Ajv2020Module from "ajv/dist/2020.js";
import { parse as parseYaml } from "yaml";

const Ajv2020 = Ajv2020Module.default ?? Ajv2020Module;

const APP = "adaptive-learner";
const RELEASE_API_URL =
  process.env.APP_RELEASE_API_URL ?? `https://api.github.com/repos/astrapi69/${APP}/releases/latest`;
const RAW_BASE_URL = process.env.APP_RAW_BASE_URL ?? `https://raw.githubusercontent.com/astrapi69/${APP}`;
const TOKEN_HOST = "api.github.com";
const RELEASE_TAG = /^v\d+\.\d+\.\d+$/;
const FETCH_TIMEOUT_MS = 30_000;
const PROBE_FIELD = "app_schema_gate_probe";

const SCHEMAS = [
  { kind: "lesson", file: "lesson.schema.json" },
  { kind: "manifest", file: "content-manifest.schema.json" },
];

/** The gate could not check. Never a pass: the process exits 2. */
class CannotCheck extends Error {}

// --- arguments ---------------------------------------------------------------

/** Parse the command line into `{ repoRoot, schemaDir, release }`. */
function parseArguments(argv) {
  const options = { repoRoot: ".", schemaDir: null, release: null };
  const named = { "--schema-dir": "schemaDir", "--release": "release" };
  for (let index = 0; index < argv.length; index += 1) {
    const argument = argv[index];
    if (argument in named) {
      const value = argv[(index += 1)];
      if (value === undefined || value.startsWith("--")) throw new CannotCheck(`${argument} needs a value`);
      options[named[argument]] = value;
    } else if (argument.startsWith("--")) {
      throw new CannotCheck(`unknown option ${argument}`);
    } else {
      options.repoRoot = argument;
    }
  }
  return options;
}

// --- the released schemas ------------------------------------------------------

/** GET a URL as text; the token goes to api.github.com and to no other host. */
async function fetchText(url) {
  const headers = { "User-Agent": "content-app-schema-gate" };
  const token = process.env.GITHUB_TOKEN || process.env.GH_TOKEN;
  if (token && new URL(url).host === TOKEN_HOST) {
    headers.Authorization = `Bearer ${token}`;
    headers.Accept = "application/vnd.github+json";
  }
  let response;
  try {
    response = await fetch(url, { headers, signal: AbortSignal.timeout(FETCH_TIMEOUT_MS) });
  } catch (error) {
    const cause = error.cause?.code ?? error.cause?.errors?.[0]?.code ?? error.name;
    throw new CannotCheck(`${url} did not answer (${cause})`);
  }
  if (!response.ok) throw new CannotCheck(`${url} answered ${response.status}`);
  return response.text();
}

/** Parse JSON that must be an object, or say which source was not. */
function parseJsonObject(text, source) {
  let value;
  try {
    value = JSON.parse(text);
  } catch {
    throw new CannotCheck(`${source} is not JSON`);
  }
  if (value === null || typeof value !== "object" || Array.isArray(value)) {
    throw new CannotCheck(`${source} is not a JSON object`);
  }
  return value;
}

/** A release tag as the app cuts them (vX.Y.Z), or the gate cannot check. */
function releaseTag(tag, source) {
  if (typeof tag !== "string" || !RELEASE_TAG.test(tag)) {
    throw new CannotCheck(`${source} names no release tag of the form vX.Y.Z (got ${JSON.stringify(tag)})`);
  }
  return tag;
}

/** The tag of the app's newest release. */
async function newestRelease() {
  const release = parseJsonObject(await fetchText(RELEASE_API_URL), RELEASE_API_URL);
  return releaseTag(release.tag_name, RELEASE_API_URL);
}

/**
 * Where the schemas come from: `{ label, read(file) }`. A schema directory is
 * read offline; otherwise the named release, or the newest one.
 */
async function schemaSource({ schemaDir, release }) {
  if (schemaDir) {
    return {
      label: `the schema directory ${schemaDir}`,
      read: async (file) => {
        const path = join(schemaDir, file);
        if (!existsSync(path)) throw new CannotCheck(`${path} does not exist`);
        return { text: readFileSync(path, "utf8"), source: path };
      },
    };
  }
  const tag = release ? releaseTag(release, "--release") : await newestRelease();
  return {
    label: `${APP} ${tag}`,
    read: async (file) => {
      const url = `${RAW_BASE_URL}/${tag}/schema/${file}`;
      return { text: await fetchText(url), source: url };
    },
  };
}

/** The first `format` keyword in a schema, or null. Data keywords are not schemas. */
function firstFormat(node) {
  if (Array.isArray(node)) {
    for (const child of node) {
      const found = firstFormat(child);
      if (found) return found;
    }
    return null;
  }
  if (node === null || typeof node !== "object") return null;
  if (typeof node.format === "string") return node.format;
  for (const [key, child] of Object.entries(node)) {
    if (["enum", "const", "default", "examples"].includes(key)) continue;
    const found = firstFormat(child);
    if (found) return found;
  }
  return null;
}

/**
 * Compile one released schema and prove it can still tell a known field from
 * an unknown one. Returns `{ validate, version }`.
 */
function compileSchema(text, source, kind) {
  const schema = parseJsonObject(text, source);
  const version = schema["x-schema-version"];
  if (typeof version !== "string" || version === "") {
    throw new CannotCheck(`${source} carries no x-schema-version, so it is not a released ${kind} schema`);
  }
  const format = firstFormat(schema);
  if (format) {
    throw new CannotCheck(
      `${source} uses the keyword format (${format}); this gate does not check formats and has to learn them first`,
    );
  }
  let validate;
  try {
    validate = new Ajv2020({ allErrors: true, strict: false }).compile(schema);
  } catch (error) {
    throw new CannotCheck(`${source} does not compile as a JSON Schema: ${error.message}`);
  }
  validate({ [PROBE_FIELD]: true });
  const refused = (validate.errors ?? []).some(
    (error) => error.keyword === "additionalProperties" && error.params.additionalProperty === PROBE_FIELD,
  );
  if (!refused) {
    throw new CannotCheck(
      `${source} accepts a field it does not know, so this gate could not see the difference it exists for`,
    );
  }
  return { validate, version };
}

// --- the content ---------------------------------------------------------------

function* walk(directory) {
  for (const name of readdirSync(directory).sort()) {
    const path = join(directory, name);
    if (statSync(path).isDirectory()) yield* walk(path);
    else yield path;
  }
}

/** The root manifest, parsed. Without it nothing is known about the sets. */
function readRootManifest(repoRoot) {
  const path = join(repoRoot, "manifest.yaml");
  if (!existsSync(path)) throw new CannotCheck(`${path} does not exist; is this a content repository?`);
  try {
    return parseYaml(readFileSync(path, "utf8"));
  } catch (error) {
    throw new CannotCheck(`${path} is not valid YAML: ${error.message}`);
  }
}

/** The lessons and set manifests under sets/, as the engine gate walks them. */
function contentFiles(repoRoot) {
  const lessons = [];
  const manifests = [];
  const sets = join(repoRoot, "sets");
  if (!existsSync(sets)) return { lessons, manifests };
  for (const path of walk(sets)) {
    const file = relative(repoRoot, path).split(sep).join("/");
    if (file.includes("/lessons/") && file.endsWith(".json")) lessons.push(file);
    else if (file.endsWith("manifest.yaml")) manifests.push(file);
  }
  return { lessons, manifests };
}

/** One ajv error as `<pointer> <message>`, naming the field or the allowed values. */
function describe(error, kind) {
  const where = error.instancePath || `/${kind}`;
  let detail = "";
  if (error.keyword === "additionalProperties") detail = ` (${error.params.additionalProperty})`;
  else if (error.keyword === "enum") detail = ` (${error.params.allowedValues.join(", ")})`;
  return `${where} ${error.message ?? "is invalid"}${detail}`;
}

/**
 * What a schema says about one document. An optional field is "this or null"
 * in these schemas, so every real finding drags a "must be null" and an
 * "anyOf" line behind it; those are left out while a real one is there.
 */
function findings(validate, document, kind) {
  if (validate(document)) return [];
  const errors = validate.errors ?? [];
  const wrapper = (error) =>
    error.keyword === "anyOf" || error.keyword === "oneOf" || (error.keyword === "type" && error.params.type === "null");
  const real = errors.filter((error) => !wrapper(error));
  return [...new Set((real.length ? real : errors).map((error) => describe(error, kind)))];
}

/** Read and validate one file; a file that cannot be parsed is a finding. */
function checkFile(repoRoot, file, validate, kind) {
  const text = readFileSync(join(repoRoot, file), "utf8");
  let document;
  try {
    document = kind === "lesson" ? JSON.parse(text) : parseYaml(text);
  } catch (error) {
    return [`not valid ${kind === "lesson" ? "JSON" : "YAML"}: ${error.message}`];
  }
  return findings(validate, document, kind);
}

// --- the run -------------------------------------------------------------------

/** Validate the repository; returns the problems as `[{ file, errors }]`. */
function checkRepository(repoRoot, compiled) {
  const rootManifest = readRootManifest(repoRoot);
  const { lessons, manifests } = contentFiles(repoRoot);
  const listedSets = Array.isArray(rootManifest?.sets) ? rootManifest.sets.length : 0;
  if (listedSets > 0 && lessons.length === 0) {
    throw new CannotCheck(`the root manifest lists ${listedSets} set(s), but no lesson was found under sets/`);
  }
  const problems = [];
  const note = (file, errors) => errors.length && problems.push({ file, errors });
  for (const file of lessons) note(file, checkFile(repoRoot, file, compiled.lesson.validate, "lesson"));
  for (const file of manifests) note(file, checkFile(repoRoot, file, compiled.manifest.validate, "manifest"));
  note("manifest.yaml", findings(compiled.manifest.validate, rootManifest, "manifest"));
  return { problems, lessons: lessons.length, manifests: manifests.length + 1 };
}

async function main() {
  const options = parseArguments(process.argv.slice(2));
  const source = await schemaSource(options);
  const compiled = {};
  for (const { kind, file } of SCHEMAS) {
    const { text, source: origin } = await source.read(file);
    compiled[kind] = compileSchema(text, origin, kind);
  }
  console.log(
    `app-schema: ${source.label} (lesson schema ${compiled.lesson.version}, manifest schema ${compiled.manifest.version})`,
  );
  console.log("app-schema: both schemas refuse a field they do not know (probe ok)");

  const { problems, lessons, manifests } = checkRepository(options.repoRoot, compiled);
  console.log(
    `app-schema: ${lessons} lesson(s), ${manifests} manifest(s) checked - ${problems.length} file(s) with errors`,
  );
  if (problems.length === 0) return 0;
  for (const { file, errors } of problems) {
    console.error(`\nFAIL ${file}`);
    for (const error of errors) console.error(`   ${error}`);
  }
  console.error(
    `\napp-schema: ${source.label} does not accept the file(s) above. Content the newest app release ` +
      "rejects does not load for a learner: wait for the release that knows the field or value, or leave it out until then.",
  );
  return 1;
}

try {
  process.exitCode = await main();
} catch (error) {
  const reason = error instanceof CannotCheck ? error.message : (error.stack ?? String(error));
  console.error(`app-schema: cannot check: ${reason}`);
  console.error("app-schema: the gate fails closed; nothing is known about this content until it can check.");
  process.exitCode = 2;
}
