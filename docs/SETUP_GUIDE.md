# Setup guide: from your laptop to AWS

This guide takes the project from zero to a live app on AWS, with a Jenkins pipeline that
tests, builds and deploys it automatically. Do the phases in order: each one builds on the last.

| Phase | You'll learn | Time |
|---|---|---|
| 0. Install and sign up | | 30 min |
| 1. Run it on your laptop | Python virtual environments, environment variables | 20 min |
| 2. Git and GitHub | commit, push, branches, pull requests | 30 min |
| 3. Docker | images, containers, multi-stage builds, Compose | 30 min |
| 4. Jenkins CI | pipelines, stages, test reports, polling | 45 min |
| 5. Docker Hub (CD part 1) | registries, credentials, image tags | 20 min |
| 6. AWS: IAM, S3, EC2 (CD part 2) | users vs roles, least privilege, security groups, SSH | 90 min |
| 7. The full loop | push code → live in minutes | 15 min |
| 8. Clean up | avoiding charges | 10 min |

Commands are shown for **macOS/Linux**. Where Windows (PowerShell) differs, it's shown too.

---

## Phase 0: Install and sign up

**Install on your laptop**

1. **Python 3.12** from <https://www.python.org/downloads/> (on Windows, tick *Add python.exe to PATH*).
2. **Git** from <https://git-scm.com/downloads>.
3. **Docker Desktop** from <https://www.docker.com/products/docker-desktop/>. Start it and wait until it says *Engine running*.
4. **VS Code** (recommended) from <https://code.visualstudio.com/>.

Check them:

```bash
python --version      # Python 3.12.x  (macOS/Linux may need: python3 --version)
git --version
docker --version
docker compose version
```

**Create free accounts**

- **GitHub**: <https://github.com>
- **Docker Hub**: <https://hub.docker.com>. Your username must be lowercase for image names.
- **AWS**: <https://aws.amazon.com/free> (needs a card for identity checks; new accounts get Free plan credits)
- **An AI key** (pick one; both have free tiers):
  - Google Gemini: <https://aistudio.google.com/apikey> → *Create API key*
  - Groq: <https://console.groq.com/keys> → *Create API Key*

> **Privacy:** free AI tiers may use what you send to improve their models. Only upload
> documents you'd be happy to share: no work files, customer data or anything confidential.

---

## Phase 1: Run it on your laptop

Unzip the project and open a terminal in the `rag-assistant` folder.

```bash
# 1. Create an isolated Python environment for this project
python -m venv .venv
source .venv/bin/activate              # Windows: .venv\Scripts\activate
# Your prompt now starts with (.venv)

# 2. Install the libraries (app + test tools)
pip install -r requirements-dev.txt

# 3. Run the tests: you should see "72 passed"
pytest

# 4. Create your settings file
cp .env.example .env                   # Windows: copy .env.example .env

# 5. Start the app
uvicorn app.main:app --reload --env-file .env
```

Open <http://localhost:8000>. Drag both files from `sample_docs/` onto the page and ask
*"How many vacation days do new employees get?"* With `LLM_PROVIDER=none` you get the best
matching sentences.

**Turn on the AI model:** open `.env`, set

```
LLM_PROVIDER=gemini        # or groq
LLM_API_KEY=your-key-here
```

Save, stop the server (Ctrl+C) and start it again. Now answers are written by the model and cite
`[1]`, `[2]`. Also try <http://localhost:8000/docs> to call the API from the browser.

**What just happened:** `.env` holds settings and secrets *outside* the code. The same code
runs anywhere; only the environment changes. That idea comes back in every phase.

---

## Phase 2: Git and GitHub

**One-time Git setup**

```bash
git config --global user.name "Your Name"
git config --global user.email "you@example.com"
git config --global init.defaultBranch main
```

**First commit**

```bash
git init
git status                  # .env and .venv are NOT listed: .gitignore keeps them out
git add .
git commit -m "Initial commit: RAG document assistant"
```

> Always run `git status` before committing and check that `.env` isn't listed.
> If you ever push a key by mistake, delete the key on the provider's site immediately.

**Push to GitHub**

1. On GitHub: **New repository** → name `rag-assistant` → **Public** → *don't* add a README → **Create**.
2. Copy the commands GitHub shows under *"…push an existing repository"*:

```bash
git remote add origin https://github.com/YOUR-USERNAME/rag-assistant.git
git branch -M main
git push -u origin main
```

GitHub asks you to sign in in the browser the first time.

**Practise the team workflow (branch → pull request → merge)**

```bash
git switch -c feature/new-title              # create and switch to a branch
# Edit app/static/index.html: change both "Doc Q&amp;A Assistant" texts to "My Doc Assistant"
git add app/static/index.html
git commit -m "Rename the app title"
git push -u origin feature/new-title
```

On GitHub, click **Compare & pull request** → **Create pull request** → **Merge** → **Delete branch**. Then:

```bash
git switch main
git pull                                      # bring the merged change down
git branch -d feature/new-title
```

> `tests/test_api.py` checks the page title. Update that test too, or the pipeline in Phase 4
> will (correctly) fail. That's CI doing its job.

Commands to know: `git log --oneline`, `git diff`, `git restore <file>` (undo local edits),
`git revert <commit>` (undo a pushed commit safely).

---

## Phase 3: Docker

```bash
# Build the image (runs the Dockerfile; the first build takes a few minutes)
docker build -t rag-assistant .

# Run it: map port 8000 on your laptop to 8000 in the container, pass your .env
docker run --rm -p 8000:8000 --env-file .env rag-assistant
```

Open <http://localhost:8000>. Stop with Ctrl+C. Uploaded files vanish when the container is
removed, which is why Compose adds a **volume**:

```bash
docker compose up --build -d      # build and start in the background
docker compose ps                 # STATUS shows (healthy) once /health answers
docker compose logs -f            # follow the logs (Ctrl+C to stop following)
docker compose restart            # your uploads are still there afterwards
docker compose down               # stop (the volume and your files are kept)
```

**Read the `Dockerfile`.** It has three stages:

| Stage | Contains | Used for |
|---|---|---|
| `base` | Python + app libraries | Shared by the other two |
| `test` | + pytest, ruff, all code and tests | Jenkins runs lint and tests inside it |
| `runtime` | + only `app/`, runs as non-root user | The image that gets deployed |

Things to notice: `requirements.txt` is copied *before* the code so the library layer is
cached; `HEALTHCHECK` lets Docker know if the app is alive; `.dockerignore` keeps `.env` and
`.git` out of the image.

Try: `docker build --target test -t rag-test .` then `docker run --rm rag-test` (runs lint + tests).

Useful commands: `docker images`, `docker ps -a`, `docker logs <name>`,
`docker exec -it <name> sh`, `docker system prune` (clean up space).

---

## Phase 4: Jenkins CI

Jenkins runs in a Docker container on your laptop and uses your Docker Desktop to build images.

**Start Jenkins**

```bash
cd jenkins
docker compose up -d --build        # first build downloads Jenkins and plugins (a few minutes)
docker exec jenkins cat /var/jenkins_home/secrets/initialAdminPassword
cd ..
```

1. Open <http://localhost:8080> and paste the password.
2. Click **Install suggested plugins**.
3. Create your admin user. Keep the Jenkins URL as `http://localhost:8080/`.

**Create the pipeline job**

1. **New Item** → name `rag-assistant` → **Pipeline** → **OK**.
2. Scroll to **Pipeline**:
   - Definition: **Pipeline script from SCM**
   - SCM: **Git**
   - Repository URL: `https://github.com/YOUR-USERNAME/rag-assistant.git`
   - Branch Specifier: `*/main`
   - Script Path: `Jenkinsfile`
3. **Save** → **Build Now**.

Click the build number → **Console Output** to watch it live, or open the job page to see the
stage view: Checkout → Build test image → Lint → Unit tests → Build app image → Smoke test.
The push and deploy stages are skipped for now. Under the build, **Test Result** shows all 72
tests.

**See CI catch a bug.** Break something on purpose, for example in `app/chunker.py` change
`step = chunk_size - overlap` to `step = chunk_size`. Commit and push. Within ~5 minutes
Jenkins notices (it polls GitHub) and the **Unit tests** stage goes red, showing which test
failed. Revert the change (`git revert HEAD` then `git push`) and watch it go green again.

> Why polling? GitHub can't reach `localhost`, so webhooks don't work for a laptop Jenkins.
> A company Jenkins runs on a server and uses webhooks so builds start instantly.

---

## Phase 5: Push images to Docker Hub

1. **Docker Hub token**: Docker Hub → your avatar → **Account settings** → **Personal access
   tokens** → **Generate new token** → access **Read & Write** → copy it.
2. **Store it in Jenkins**: **Manage Jenkins** → **Credentials** → **System** → **Global
   credentials** → **Add Credentials**:
   - Kind: **Username with password**
   - Username: your Docker Hub username
   - Password: the token
   - ID: `dockerhub-creds` (must match the Jenkinsfile exactly)
3. **Edit the `Jenkinsfile`**: set `DOCKERHUB_USER = 'yourdockerhubname'`. Commit and push.
4. In Jenkins, open the job → **Build with Parameters** → tick **PUSH_IMAGE** → **Build**.

Check Docker Hub: you'll see `yourdockerhubname/rag-assistant` with two tags, the build number
and `latest`. Every build gets its own tag, which is what makes rollbacks possible.

> The image is public, which is fine because it contains no secrets: keys come from
> environment variables at run time, never from the image.

---

## Phase 6: AWS (IAM, S3, EC2)

**Choose one region and use it for everything** (top-right of the AWS console), for example
`ca-central-1` (Canada) or `ap-south-1` (Mumbai).

### 6.1 Secure the account (IAM)

1. **MFA on the root user**: top-right account menu → **Security credentials** → **Assign MFA device**.
2. **Budget alert**: search **Budgets** → **Create budget** → **Use a template** → **Zero spend
   budget** → your email. You'll get an email the moment anything costs money.
3. **An admin IAM user for daily work** (stop using root):
   IAM → **Users** → **Create user** → name `admin-yourname` → tick **Provide user access to the
   AWS Management Console** → *I want to create an IAM user* → set a password → **Attach policies
   directly** → `AdministratorAccess` → **Create user**. Save the sign-in URL, sign out, sign in as
   this user, and add MFA to it too.

**Users vs roles (interview favourite):** a *user* is a person with a long-term password or keys.
A *role* has no password; AWS services (like EC2) take it on and get short-lived credentials
that rotate automatically. Applications should use roles, never saved access keys.

### 6.2 Create the S3 bucket

S3 → **Create bucket**:
- Name: globally unique and lowercase, e.g. `rag-assistant-docs-yourname-2026`
- Region: your chosen region
- **Block all public access: ON** (the default; keep it)
- **Create bucket**

### 6.3 Create a least-privilege policy and an EC2 role (IAM)

1. Open `deploy/s3-access-policy.json` and replace both `YOUR-BUCKET-NAME` with your bucket name.
2. IAM → **Policies** → **Create policy** → **JSON** tab → paste the file → **Next** → name
   `RagAssistantS3Access` → **Create policy**.
   (It allows only list/read/write/delete inside `documents/` in this one bucket, and nothing else.)
3. IAM → **Roles** → **Create role** → Trusted entity **AWS service** → Use case **EC2** → **Next**
   → tick `RagAssistantS3Access` → **Next** → name `rag-assistant-ec2-role` → **Create role**.

### 6.4 Launch the EC2 instance

EC2 → **Launch instance**:

| Setting | Value |
|---|---|
| Name | `rag-assistant` |
| AMI | **Amazon Linux 2023** (Free tier eligible), **64-bit (x86)** |
| Instance type | **t3.micro** (Free tier eligible) |
| Key pair | **Create new key pair** → name `rag-key`, type RSA, format **.pem** → the file downloads. Keep it safe. |
| Network settings → Edit | Create security group. Rule 1: **SSH**, port 22, source **My IP**. **Add rule**: **HTTP**, port 80, source **My IP** |
| Storage | 8 GiB gp3 (default) |
| Advanced details → IAM instance profile | `rag-assistant-ec2-role` |
| Advanced details → Metadata response hop limit | **2** (lets the app inside Docker reach the role's credentials) |
| Advanced details → User data | paste the contents of `deploy/ec2-user-data.sh` |

**Launch instance**. Wait until *Status checks* shows 3/3 passed (2–4 minutes), then copy the
**Public IPv4 address**.

> **Security group = firewall.** "My IP" means only your current internet address can reach
> the server. If your IP changes (new Wi-Fi, router restart), edit the rules and pick My IP again.

### 6.5 Connect over SSH and prepare the server

Protect the key file first:

```bash
chmod 400 ~/Downloads/rag-key.pem
```

```powershell
# Windows PowerShell
icacls.exe $HOME\Downloads\rag-key.pem /reset
icacls.exe $HOME\Downloads\rag-key.pem /grant:r "$($env:USERNAME):(R)"
icacls.exe $HOME\Downloads\rag-key.pem /inheritance:r
```

Connect (works in macOS/Linux terminals and Windows PowerShell):

```bash
ssh -i ~/Downloads/rag-key.pem ec2-user@YOUR-EC2-IP
```

On the server:

```bash
cloud-init status --wait          # waits until the user-data script finished
docker --version                  # Docker is installed
docker ps                         # if "permission denied": type exit, then ssh in again

# Prove the IAM role works, and is limited to your bucket:
aws s3 ls s3://YOUR-BUCKET-NAME                     # works (empty output is fine)
echo test > t.txt && aws s3 cp t.txt s3://YOUR-BUCKET-NAME/documents/t.txt && aws s3 rm s3://YOUR-BUCKET-NAME/documents/t.txt
aws s3 ls                                           # AccessDenied: the role can't list other buckets
```

Create the app's settings file **on the server** (it holds your API key and never goes into Git):

```bash
cat > ~/rag.env << 'EOF'
LLM_PROVIDER=gemini
LLM_API_KEY=paste-your-key-here
STORAGE_BACKEND=s3
S3_BUCKET=your-bucket-name
AWS_REGION=your-region
EOF
chmod 600 ~/rag.env
exit
```

### 6.6 Let Jenkins deploy to EC2

1. **Add the SSH key to Jenkins**: **Manage Jenkins** → **Credentials** → **System** → **Global
   credentials** → **Add Credentials**:
   - Kind: **SSH Username with private key**
   - ID: `ec2-ssh-key`
   - Username: `ec2-user`
   - Private Key → **Enter directly** → **Add** → paste the whole contents of `rag-key.pem`
     (including the `-----BEGIN` and `-----END` lines)
2. **Edit the `Jenkinsfile`**: set `EC2_HOST = 'ec2-user@YOUR-EC2-IP'`. Commit and push.
3. Jenkins → **Build with Parameters** → tick **PUSH_IMAGE** and **DEPLOY_TO_EC2** → **Build**.

The **Deploy to EC2** stage pipes `deploy/remote_deploy.sh` to the server over SSH. The script
pulls the new image, replaces the container, waits for `/health`, and rolls back to the previous
image if the new one doesn't start.

Open `http://YOUR-EC2-IP`. Your app is live on AWS. Upload a document, then check S3 → your
bucket → `documents/`: the file is there. Run another deploy: your documents are still there,
because they live in S3 and not in the container.

**Optional:** once deploys work, change both `defaultValue: false` to `true` in the Jenkinsfile.
Then every push to `main` is tested, built, pushed and deployed automatically. That's continuous
deployment.

---

## Phase 7: The full loop

1. Make a visible change (e.g. the placeholder text in `app/static/index.html`) on a branch.
2. Push, open a pull request, merge.
3. Watch Jenkins pick it up, run the stages, and deploy.
4. Refresh `http://YOUR-EC2-IP`. The badge in the top-right shows the new **build number**.

Try a failed deploy and see the rollback in action: in a branch, change the `CMD` in the
`Dockerfile` to `CMD ["python", "-c", "import sys; sys.exit(1)"]`. The smoke test should stop it
before it ever reaches EC2. That's the point of testing before deploying.

---

## Phase 8: Clean up and avoid charges

New AWS accounts on the Free plan run on credits, but don't leave things running for no reason.

- **Pause:** EC2 → select instance → **Instance state → Stop**. (The public IP changes when you
  start it again; update `EC2_HOST` and your security group if needed.)
- **Finished for good:** **Terminate** the instance, **empty and delete** the S3 bucket, delete
  the key pair and security group.
- Check **Billing and Cost Management** now and then. The zero-spend budget will email you if
  anything costs money.
- Locally: `docker compose down` in both folders; `docker system prune` frees disk space.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `python` not found (Windows) | Reinstall Python with *Add to PATH* ticked, or use `py` instead of `python` |
| `pytest` fails on the title test after Phase 2 | Update the title text in `tests/test_api.py` to match your change |
| Jenkins: `permission denied ... docker.sock` | Make sure `jenkins/docker-compose.yml` still has `user: root`, then `docker compose up -d --build` |
| Jenkins: `docker: not found` | You started the plain Jenkins image. Use `docker compose up -d --build` inside `jenkins/` |
| Jenkins doesn't build after a push | Polling starts after the first manual build. Check **Git Polling Log** on the job page |
| `Build with Parameters` missing | Run one normal build first; Jenkins reads the parameters from the Jenkinsfile then |
| Push fails `denied: requested access to the resource is denied` | `DOCKERHUB_USER` must match your Docker Hub username exactly (lowercase), and the token needs Read & Write |
| SSH: `Connection timed out` | The security group SSH rule must be **My IP** and your IP may have changed. Also check the instance is running |
| SSH: `UNPROTECTED PRIVATE KEY FILE` | Run the `chmod 400` / `icacls` commands in 6.5 |
| SSH: `Permission denied (publickey)` | Username is `ec2-user` (Amazon Linux) and you're using the right `.pem` |
| Deploy: `rag.env not found` | Create `~/rag.env` on the server (6.5) |
| App on EC2: `Unable to locate credentials` | Set **Metadata response hop limit = 2**: EC2 → instance → Actions → Instance settings → Modify instance metadata options. Also check the IAM role is attached |
| App on EC2: `AccessDenied` from S3 | Bucket name in `rag.env` must match the policy exactly; the policy only allows the `documents/` folder |
| `exec format error` on EC2 | The image was built for the wrong CPU type. The Jenkinsfile builds `linux/amd64` for t3.micro; if you chose a t4g (ARM) instance, change it to `linux/arm64` |
| `$'\r': command not found` | Windows line endings. `.gitattributes` prevents this for new clones; re-clone the repo |
| Answers say "AI unavailable" | Check `LLM_API_KEY`, or you hit the free tier's rate limit. Wait a minute and retry |
| Can't open `http://EC2-IP` | Use **http** (not https), check the HTTP rule in the security group, then `ssh` in and run `docker ps` and `docker logs rag-assistant` |
