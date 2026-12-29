# hello-world-agent-specs

One hello world agent, declared once in YAML and built for three agent frameworks and four destinations. It joins the agent of [adk-hello-world-gemma4-local](https://github.com/xbill9/adk-hello-world-gemma4-local) (time, weather and hour differences) with the spec generator of [strands-multi-agent-loop-specs](https://github.com/xbill9/strands-multi-agent-loop-specs).

A build is named by a tag, `<framework>-<destination>`:

| | `local` | `gcp` | `aws` | `azure` |
| --- | --- | --- | --- | --- |
| **Agent Development Kit** | `adk-local` | `adk-gcp` | `adk-aws` | `adk-azure` |
| **Strands Agents** | `strands-local` | `strands-gcp` | `strands-aws` | `strands-azure` |
| **Microsoft Agent Framework** | `maf-local` | `maf-gcp` | `maf-aws` | `maf-azure` |
| Model | Gemma 4 E2B on llama.cpp | `gemini-3-flash-preview` on Vertex AI | `us.amazon.nova-2-lite-v1:0` on Bedrock | `gpt-5.4-mini` on Microsoft Foundry |
| Host | Docker on this machine | Cloud Run | Bedrock AgentCore Runtime | Azure Container Apps |

```
specs/agents/weather_time_agent.yaml   the agent: instruction, description, tools
specs/hello.yaml                       variants, destinations (model + host), and the tags to build
specs/evals/weather_time_agent.yaml    ten cases, scored by code
hellogen/template/                     the tools, the HTTP service, one file per framework, one per framework and model API
        │  make generate
        ▼
build/<tag>/                           app/, a Dockerfile, pinned requirements
        │  make apply TARGET=<tag>
        ▼
the tag's destination
```

The agent spec names no framework, model or cloud. A key, tool, host or model API the generator does not know is an error.

## Status, 2026-12-28

The ten eval cases, with the containers on one machine (Core i7-1360P): passed, and median seconds per case.

| | Gemma 4 E2B on llama.cpp, CPU (`local`) | `gpt-5.4-mini` on Foundry (`azure`) |
| --- | --- | --- |
| Agent Development Kit | 9 of 10, 8.95 s | 30 of 30, 1.53 s |
| Strands Agents | 8 of 10, 7.67 s | 30 of 30, 1.55 s |
| Microsoft Agent Framework | 10 of 10, 9.46 s | 30 of 30, 1.48 s |

One trial per case for `local`, three for `azure`; the two evals ran at the same time. Every failure is in the `summary.json` of its run under `results/`.

- 🟢 All 12 images build and start.
- 🟢 The three-agent mix, all on Gemma 4 E2B on this machine (2026-12-29): 10 of 10, median 19.88 s, one trial per case.
- ⚠️ A mix with a cloud model in it has not been run.
- ⚠️ The `gcp` and `aws` builds have not called their models yet.
- ⚠️ `make apply` has not been run for `gcp`, `aws` or `azure`. The tests cover what the deployers would send, and the three AgentCore code zips build with arm64 wheels.

## Run it

You need Docker, `python3`, and the sign-in of each cloud you use: `gcloud auth login` and `gcloud auth application-default login`, `aws login`, `az login`.

```bash
make serve                       # Gemma 4 E2B on 127.0.0.1:8090, for the local tags
make up TARGET=local             # the containers on this machine
make ask TARGET=local            # "What time is it in Tokyo?"
make eval TARGET=local

make up TARGET=adk-azure         # a cloud tag's container here, calling that cloud's model
make apply TARGET=adk-azure      # the same build, deployed
make ask TARGET=adk-azure AT=cloud
make destroy TARGET=azure
```

`TARGET` takes a tag, a framework (`adk`), a destination (`gcp`), `all`, or several with commas. `make help` lists the rest.

`serve.sh` reads the llama.cpp binary and the weights from a [gemma4-dev](https://github.com/xbill9/gemma4-dev) rig; set `RIG` to the one for your machine. The azure tags need a Foundry account with a `gpt-5.4-mini` deployment in the resource group named by `foundry_group`; `make foundry` in [maf-multi-agent-loop-specs](https://github.com/xbill9/maf-multi-agent-loop-specs) creates it.

### Three agents over A2A

`make mix` runs the same hello world as three agents on this machine: a front agent that talks to the user, a time agent and a weather agent. The front agent has no tools of its own and asks the other two over [A2A](https://a2a-protocol.org). Each one runs on any tag.

```bash
make mix                         # adk-local in front, strands-local for time, maf-local for weather
make ask TARGET=mix PROMPT="What's the time and the weather in Berlin?"
make eval TARGET=mix             # the same ten cases, graded on the tools behind the remote agents
make down TARGET=mix

make mix FRONT=adk-local TIME=strands-azure WEATHER=maf-gcp
```

`ask` prints who answered, with the agents asked over A2A below the one that asked:

```
[front_agent on adk-local, gemma-4-e2b, 36.484 s, weather_agent(What is the weather in Berlin?), time_agent(What is the time in Berlin?)]
  [weather_agent on maf-local, gemma-4-e2b, 12.825 s, get_weather(Berlin)]
  [time_agent on strands-local, gemma-4-e2b, 18.591 s, get_current_time(Berlin)]
```

The agents are in `specs/agents/`, and their default tags and ports under `mix` in `specs/hello.yaml`. `make apply` does not deploy the mix.

### What `make apply` makes

| Destination | Creates | Who can call it |
| --- | --- | --- |
| `local` | a container on 127.0.0.1 | this machine |
| `gcp` | a Cloud Run service per tag, one service account with `roles/aiplatform.user` | callers with an IAM identity token |
| `aws` | an AgentCore runtime per tag, one IAM role, one S3 bucket for the code zips | SigV4-signed calls |
| `azure` | a container app per tag, one registry, environment and identity in `hello-agents-rg` | the IP address that ran `apply`; there is no other authentication |

`make destroy` with a whole destination also deletes the shared parts. The Foundry account is kept.

## The service

Every build has the same HTTP interface: `POST /run` (and `/invocations`, for AgentCore) takes `{"prompt": "..."}` or `{"turns": ["...", "..."]}` and returns every reply with the tool calls behind it. Each request is a conversation of its own and nothing is kept afterwards. The same agent answers A2A at `/a2a`.

## Change something

- **The agent:** edit `specs/agents/weather_time_agent.yaml`, then `make generate`. A new tool is a `get_*` function in `hellogen/template/tools.py`.
- **A model or region:** edit the destination in `specs/hello.yaml`. All of its tags follow.
- **A new destination:** a block in `specs/hello.yaml`, tags under `targets`, `make lock`. A new host also needs a deployer beside `hellogen/gcp.py`; a new model API needs a `models/<framework>_<api>.py` for each framework.

`make check` fails when `build/` does not match the specs. `make test` runs the three local builds against a scripted model: a tool call and its reply, empty turns asked again, a second turn that has the first, and separate requests. `make test-image` starts all 12 images.
