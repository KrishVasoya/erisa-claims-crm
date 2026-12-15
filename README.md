# ERISA Recovery Developer Challenge: Mini Claims CRM

This challenge **is** the application for our **Software Engineer, Claims Platform** opening. Build it, put it on GitHub, and send us the link.

**Role:** [Software Engineer, Claims Platform](https://www.erisarecovery.com/careers/software-engineer), full-time and on-site in Plano, TX.<br>
**Applications:** Open until the role is filled. We review submissions as they arrive.

## The business

Insurance companies deny or underpay hospital claims every day. ERISA Recovery works those claims for hospitals: our analysts file appeals, call the insurance company (the **payer**) to follow up, and track every payment until the claim is resolved.

A few things are true about our work:

- An appeal has to be filed within **180 days of the day we receive the denial letter**. Miss that window and the money is gone for good.
- A claim is paid when the payer's money arrives, not when someone says it will.
- A final denial closes a claim. A person can reopen it, but we always need to know why.
- Every morning, each analyst needs to know which claims to work first. Deadlines matter most; after that, the money still owed.
- Hospitals send us their claims again and again. The most recent version of a claim is the one we trust.
- Call notes record what a payer's rep said. Reps are often wrong.
- Claims data contains patient information. Treat this data as if it were real.

## What to build

A small CRM our analysts could use every day. It should let them:

- Sign in, so we always know who did what.
- Import the claim files a hospital sends us.
- See the claims to work today, in the right order.
- Open a claim and see its history and payments.
- Log their work on a claim, whether it was a call, an email, a chat or a note, and correct an entry when they get something wrong.
- Change a claim's status as it moves toward payment or a final denial.
- See a dashboard of the money we've recovered: this month, over time, by hospital and by payer.
- Get an AI-written summary of a claim's history, and an AI-written narrative for the dashboard.

Our analysts are busy and not technical. If they can't use your app without help, it doesn't matter how good the code is.

**Required stack:** a **React** frontend and a **FastAPI** backend, with a SQL database that runs locally with no setup (SQLite is fine). You design the database and the API. Everything else is your choice: pick your libraries the way you would at work.

## The data

The four files in [`data/`](data/) are a sample of what hospitals send us. All of it is made up: there are no real patients, hospitals or payers.

| File | What it holds |
|---|---|
| `accounts.csv` | The hospitals we work for |
| `claims.csv` | Denied claims |
| `payments.csv` | Payments from payers |
| `activities.csv` | Calls and notes logged by analysts |

The files come from different hospital systems, and they are not clean. Finding the problems and deciding how to handle them is part of the challenge. Write down what you found and what you decided.

New files arrive every week in the same format, so your app must be able to import more of them, not just this sample. We'll test it with data you haven't seen.

## AI features

We'll run your app against our own model server, so configure the AI through these environment variables, and don't hardcode a provider or a model:

```
LLM_BASE_URL=http://localhost:11434/v1
LLM_MODEL=llama3.1
LLM_API_KEY=not-needed-for-local
```

Any server that speaks the OpenAI Chat Completions API must work. You don't need a paid account: [Ollama](https://ollama.com) and [LM Studio](https://lmstudio.ai) run models locally for free.

## What to submit

A link to a **public GitHub repository** that you created. Please don't fork this repository: use the **Use this template** button, or copy the files into a new repository of your own. Include:

- The frontend and the backend.
- Your commit history, so commit as you go.
- A `README.md` that gets your app running in as few commands as possible, starting with an empty database and loading the sample data.
- A `DECISIONS.md` with the problems you found, the decisions and assumptions you made, and what you would do with more time.
- Tests where you think they matter.
- A `.env.example` with no real keys.

## How to apply

Email **careers@erisarecovery.com** with your resume and the link to your repository. If you also applied on LinkedIn or Indeed, you still need to send this email.

## What we look for

- Your app gets the business right, including with data it hasn't seen.
- A new analyst can use it without help.
- Your code is clear, and you use FastAPI, React and well-known libraries well instead of rebuilding what they already do.
- It's built like software we'd run in production: secure, observable, and ready to grow past this sample.
- You can explain every part of your code and why you built it that way.

**AI coding tools are allowed.** Use whatever helps you, as long as you understand what you submit.

## What happens next

1. We review every submission.
2. Our top candidates are invited to a Microsoft Teams call to walk us through their code, sharing their screen.
3. We check references and make an offer.

## Fine print

- **The data is fictional.** All data in this repository is made up.
- **Your code stays yours.** You keep ownership of it, and we won't use it in our products.
- **Accommodations.** If you need an accommodation to complete the challenge, email careers@erisarecovery.com.
- **Equal opportunity.** ERISA Recovery is an equal opportunity employer.
