# Como fazemos as tasks

Regras para qualquer pessoa (ou o Claude) que for trabalhar no CS2 Coach.
Resumo: **1 task do Linear = 1 branch = 1 PR = 1 merge.** Nada vai direto para a `main`.

---

## 1. Antes de começar

1. A task precisa existir no Linear (time `CS`): https://linear.app/cs-coach-demo/team/CS/active
   Se não existir, crie no formato **O que / Como / Arquivos / Pronto quando** (ver `CLAUDE.md` → Tasks).
   A seção **Arquivos** lista o que a task **cria**, **altera** (com a função/trecho) e **só lê**.
2. Confira as etiquetas:
   - **`Precisa do CS2`** → só faça numa máquina com o CS2 instalado (ou com a pasta `maps\` copiada).
   - Dependências ("blocked by") → não comece se a task que bloqueia não estiver em **Done**.
3. **Mais de uma task ao mesmo tempo:** compare a seção **Arquivos** com as tasks que já estão em
   **In Progress**. Pode começar se nenhum arquivo de "Altera" se repetir. O `CLAUDE.md` não conta,
   porque cada task edita a própria seção. Se um arquivo se repetir, espere a outra task entrar na `main`
   ou combine quem mexe em qual trecho.
4. Mova a task para **In Progress** e atribua a você. Se no meio do trabalho aparecer um arquivo que não
   estava na lista, atualize a seção **Arquivos** da task na hora (é ela que avisa quem está em paralelo).

## 2. Branch

- Sempre a partir da `main` atualizada:
  ```bat
  git checkout main
  git pull
  git checkout -b <nome-da-branch>
  ```
- **Nome da branch = o nome que o Linear sugere** (botão "Copy git branch name" na task),
  ex.: `thiagocastagnazzi/cs-5-detector-de-crosshair-placement`. Ele contém o ID (`cs-5`), que liga a
  branch à task.
- Uma branch por task. Se a task crescer demais, divida em subtasks no Linear, cada uma com sua branch.

## 3. Commits

- Pequenos e com o ID da task no começo:
  `CS-5: adiciona detector de crosshair placement`
- Mensagem em português, no imperativo, dizendo o que mudou.
- Commits feitos pelo Claude terminam com as linhas de atribuição
  (`Co-Authored-By: ...` e `Claude-Session: ...`).
- **Nunca** commitar: demos (`.dem`), `maps/*.cs2map` (arquivos da Valve), `tools/`, `reports/`, `.venv/`,
  `jogador.txt`, chaves de API. O `.gitignore` já cobre isso — não force com `git add -f`.

## 4. Antes de abrir o PR

- [ ] `pytest` passando (todos os testes, não só os novos).
- [ ] Teste novo para o que foi feito (dados sintéticos sempre que possível).
- [ ] Rodado de verdade numa demo real e conferido o resultado.
- [ ] Mudou interface (relatório ou visualizador)? Prints/vídeo do antes e depois, em desktop e celular.
- [ ] `CLAUDE.md` atualizado (arquitetura, comandos, limitações, fatos novos descobertos).
- [ ] Tarefas novas que surgiram foram criadas no Linear (e citadas no PR).

## 5. Pull Request

- **Título:** `CS-5: <título da task>`
- **Descrição:** o template (`docs/pull_request_template.md`) já vem preenchido no GitHub.
  Todas as seções são obrigatórias. **O PR tem que contar tudo o que foi feito**, de forma que alguém que
  não acompanhou entenda sem abrir o código:

| Seção | O que escrever |
|---|---|
| Task | Link da task no Linear |
| Resumo | 2–4 linhas: o problema e o que mudou para o usuário |
| O que foi feito | Lista de **todas** as mudanças, agrupadas por arquivo/módulo |
| Como testar | Passo a passo (comandos, demo usada, o que clicar) |
| Resultados | Saída dos testes, números antes/depois, prints |
| Decisões | Escolhas feitas e por quê (limiares, bibliotecas, formatos) e o que foi descartado |
| Limitações e próximos passos | O que ficou de fora e as tasks novas criadas no Linear |
| Checklist | Itens da seção 4 marcados |

- PR do Claude termina com a linha `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.
- Mova a task para **In Review** ao abrir o PR.

## 6. Revisão e merge

1. Revise o próprio diff no GitHub antes de pedir merge (arquivos indesejados, prints, debug esquecido).
2. Conflito com a `main`: atualize a branch (`git pull --rebase origin main`), rode os testes de novo.
3. **Merge com "Squash and merge"**: um commit por task na `main`, com o título do PR
   (`CS-5: ...`) e o resumo da descrição.
4. Apague a branch depois do merge.
5. Mova a task para **Done** no Linear e cole o link do PR nela (se a integração não fizer isso sozinha).

## 7. Integração Linear ↔ GitHub (recomendado)

Em **Linear → Settings → Integrations → GitHub**, conecte o repositório `cs2-coach`. Com isso, usando
o nome de branch do Linear:

- criar a branch / abrir PR → task vai para **In Progress / In Review**;
- merge do PR → task vai para **Done**, com o link do PR anexado.

## 8. Exceções

- **Correção urgente** (algo quebrado na `main`): também vira task (`Bug`), branch e PR — só que com
  prioridade **Urgent** e PR pequeno. Não existe commit direto na `main`.
- **Só documentação** (`CLAUDE.md`, este arquivo): pode juntar várias mudanças num PR de docs, mas ainda
  com task e PR.
