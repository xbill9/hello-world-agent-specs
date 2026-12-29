# One hello world agent, built from specs/ for every <framework>-<destination> tag.

TARGET ?= local
AT ?= here
TRIALS ?= 1
FRONT ?=
TIME ?=
WEATHER ?=
PROMPT ?= What time is it in Tokyo?

HELLOGEN := python3 -m hellogen

.PHONY: all help list lock install lint test test-image check plan diff generate serve stop up mix down ask eval apply destroy clean

all: help

help:
	@echo "TARGET is a tag (adk-gcp), a framework (adk), a destination (gcp), all, or several with commas; default local"
	@echo
	@echo "make list        the tags, with their model and host"
	@echo "make plan        what generate would change (make diff: with the changes)"
	@echo "make generate    specs/ -> build/"
	@echo "make serve       Gemma 4 E2B on 127.0.0.1:8090, for the local tags (make stop)"
	@echo "make up          run TARGET's containers on this machine, each with its own model (make down)"
	@echo "make mix         three agents here over A2A, each on any tag (FRONT=, TIME=, WEATHER=); then TARGET=mix for ask, eval, down"
	@echo "make apply       deploy TARGET: Docker here, Cloud Run, Bedrock AgentCore or Azure Container Apps"
	@echo "make ask         one prompt (PROMPT=..., AT=here|cloud)"
	@echo "make eval        the ten eval cases (TRIALS=n, AT=here|cloud)"
	@echo "make destroy     delete what apply made for TARGET"
	@echo "make install     what hellogen and the tests need, into python3"
	@echo "make lock        resolve every build's requirements again (needs uv)"
	@echo "make test        offline: specs, evals, and the local builds against a scripted model"
	@echo "make test-image  every image starts and answers /health (no model call)"
	@echo "make check       lint, test, build/ matches specs/"

list:
	$(HELLOGEN) list

lock:
	$(HELLOGEN) lock

install:
	python3 -m pip install pyyaml boto3 ruff fastapi uvicorn "a2a-sdk[http-server]" httpx google-adk litellm "strands-agents[openai]" agent-framework-core agent-framework-openai

lint:
	ruff check .
	ruff format --check .
	bash -n serve.sh

test:
	python3 -m unittest discover -s tests -t .

test-image: generate
	python3 -m tests.images

check: lint test
	$(HELLOGEN) check

plan:
	$(HELLOGEN) plan

diff:
	$(HELLOGEN) plan --diff

generate:
	$(HELLOGEN) generate

serve:
	@mkdir -p .hellogen
	@nohup ./serve.sh > .hellogen/llama-server.log 2>&1 < /dev/null & echo $$! > .hellogen/llama-server.pid
	@for i in $$(seq 120); do curl -sf 127.0.0.1:8090/health >/dev/null && echo "gemma-4-e2b on 127.0.0.1:8090" && exit 0; sleep 1; done; echo "not up, see .hellogen/llama-server.log"; exit 1

stop:
	-kill $$(cat .hellogen/llama-server.pid) && rm .hellogen/llama-server.pid

up:
	$(HELLOGEN) up -t $(TARGET)

mix:
	$(HELLOGEN) mix $(if $(FRONT),--front $(FRONT)) $(if $(TIME),--time $(TIME)) $(if $(WEATHER),--weather $(WEATHER))

down:
	$(HELLOGEN) down -t $(TARGET)

ask:
	$(HELLOGEN) ask -t $(TARGET) --at $(AT) "$(PROMPT)"

eval:
	$(HELLOGEN) eval -t $(TARGET) --at $(AT) --trials $(TRIALS)

apply:
	$(HELLOGEN) apply -t $(TARGET)

destroy:
	$(HELLOGEN) destroy -t $(TARGET)

clean:
	rm -rf .hellogen .ruff_cache
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
