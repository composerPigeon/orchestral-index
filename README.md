# Orchestral Index

Orchestral Index is a planned instrument and orchestral part dictionary for software that works with musical scores, including React apps that split scores into parts.

## Repository layout

| Path | Purpose |
| --- | --- |
| `data/index.json` | Canonical generated dictionary. The empty array is a placeholder and does not define the schema. |
| `src/scraper` | Python scraper and dataset generation code. The root `pyproject.toml` and `uv.lock` manage this development environment. |
| `packages/python/` | Python consumer package. |
| `packages/javascript/` | JavaScript consumer package for Node.js and browser apps, including React. |
| `packages/dotnet/` | .NET consumer package. |
| `packages/java/` | Java consumer package. |
| `packages/go/` | Go consumer package. |

## Dataset and packages

The scraper will generate `data/index.json`. Changes to dictionary records should flow through the scraper so the dataset can be regenerated. Each package will bundle the canonical JSON and expose a language-native API. The JavaScript package is intended to work in browser builds without Node.js file access.

The package directories reserve space for independent packaging and releases. The data schema, public APIs, and release setup are still to be defined. The project website will live in a separate repository.
