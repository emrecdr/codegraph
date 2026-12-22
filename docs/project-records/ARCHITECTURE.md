# Architecture

<!-- The system as it is now, not how it got here. Change it in the pull request that changes a boundary.
Stop at the container level. Do not describe classes, functions or columns: the code does that better.
Does a design document exist already? Link to it, and delete each section below that it covers. -->

`CLAUDE.md` describes the modules in section "Architecture", the invariants in section "Invariants", and the second package in section "codegraph_rag". This file does not repeat it.

## Context

```mermaid
flowchart LR
    tools["adk-spec and adk-review"] -->|"file texts"| lib["codegraph"]
    lib -->|"graph"| tools
    spec["adk-spec"] -->|"one repository's search: codegraph_rag.repository, search.question"| rag
    person(["Developer or coding agent"]) -->|"Python, command line or MCP"| rag["codegraph_rag"]
    rag --> lib
    repos[("Git repositories")] --> rag
```
