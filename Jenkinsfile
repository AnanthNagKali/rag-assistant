// CI/CD pipeline for the Doc Q&A Assistant.
//
//   CI (every run):  checkout -> build test image -> lint -> unit tests -> build app image -> smoke test
//   CD (optional):   push image to Docker Hub -> deploy to EC2
//
// The CD stages are switched off until you've set up the credentials (see docs/SETUP_GUIDE.md).
// Turn them on with the "Build with Parameters" checkboxes, or flip the defaults below to true.

pipeline {
    agent any

    parameters {
        booleanParam(name: 'PUSH_IMAGE', defaultValue: false,
            description: 'Push the image to Docker Hub (needs the dockerhub-creds credential)')
        booleanParam(name: 'DEPLOY_TO_EC2', defaultValue: false,
            description: 'Deploy to EC2 after pushing (needs PUSH_IMAGE, the ec2-ssh-key credential and EC2_HOST)')
    }

    environment {
        DOCKERHUB_USER = 'your-dockerhub-username'          // <-- CHANGE ME (lowercase)
        IMAGE_NAME     = "${DOCKERHUB_USER}/rag-assistant"
        IMAGE_TAG      = "${BUILD_NUMBER}"
        EC2_HOST       = 'ec2-user@YOUR-EC2-PUBLIC-IP'      // <-- CHANGE ME (only needed to deploy)
    }

    triggers {
        // Jenkins on your laptop can't receive GitHub webhooks, so it checks GitHub
        // for new commits every ~5 minutes instead.
        pollSCM('H/5 * * * *')
    }

    options {
        buildDiscarder(logRotator(numToKeepStr: '10'))
        timeout(time: 30, unit: 'MINUTES')
        disableConcurrentBuilds()
    }

    stages {
        stage('Checkout') {
            steps {
                checkout scm
                sh 'git log -1 --oneline'
            }
        }

        stage('Build test image') {
            steps {
                sh 'docker build --target test -t ${IMAGE_NAME}:test-${IMAGE_TAG} .'
            }
        }

        stage('Lint') {
            steps {
                sh 'docker run --rm ${IMAGE_NAME}:test-${IMAGE_TAG} ruff check .'
            }
        }

        stage('Unit tests') {
            steps {
                sh 'docker run --name tests-${BUILD_NUMBER} ${IMAGE_NAME}:test-${IMAGE_TAG} pytest --junitxml=reports/junit.xml'
            }
            post {
                always {
                    // Copy the test report out of the container so Jenkins can show it (pass/fail per test).
                    sh 'mkdir -p reports && docker cp tests-${BUILD_NUMBER}:/app/reports/junit.xml reports/junit.xml || true'
                    sh 'docker rm -f tests-${BUILD_NUMBER} || true'
                    junit allowEmptyResults: true, testResults: 'reports/junit.xml'
                }
            }
        }

        stage('Build app image') {
            steps {
                // --platform linux/amd64 matches the t3.micro EC2 instance (Intel/AMD CPU), so the
                // image runs there even if this laptop is an Apple Silicon (ARM) Mac.
                sh '''
                    docker build --target runtime --platform linux/amd64 \
                        --build-arg APP_VERSION=${IMAGE_TAG} \
                        -t ${IMAGE_NAME}:${IMAGE_TAG} \
                        -t ${IMAGE_NAME}:latest .
                '''
            }
        }

        stage('Smoke test') {
            // Start the real image and check /health answers before we ship it anywhere.
            steps {
                sh '''
                    docker rm -f smoke-${BUILD_NUMBER} 2>/dev/null || true
                    docker run -d --name smoke-${BUILD_NUMBER} ${IMAGE_NAME}:${IMAGE_TAG}
                    for i in $(seq 1 20); do
                        if docker exec smoke-${BUILD_NUMBER} python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).read().decode())"; then
                            echo "Smoke test passed"
                            exit 0
                        fi
                        sleep 2
                    done
                    echo "App never became healthy. Container logs:"
                    docker logs smoke-${BUILD_NUMBER}
                    exit 1
                '''
            }
            post {
                always {
                    sh 'docker rm -f smoke-${BUILD_NUMBER} || true'
                }
            }
        }

        stage('Push to Docker Hub') {
            when { expression { return params.PUSH_IMAGE } }
            steps {
                // Single quotes: the shell (not Groovy) expands $DH_TOKEN, so the secret never
                // ends up in the build log or Groovy string interpolation.
                withCredentials([usernamePassword(credentialsId: 'dockerhub-creds',
                                                  usernameVariable: 'DH_USER',
                                                  passwordVariable: 'DH_TOKEN')]) {
                    sh '''
                        echo "$DH_TOKEN" | docker login -u "$DH_USER" --password-stdin
                        docker push ${IMAGE_NAME}:${IMAGE_TAG}
                        docker push ${IMAGE_NAME}:latest
                        docker logout
                    '''
                }
            }
        }

        stage('Deploy to EC2') {
            when { expression { return params.PUSH_IMAGE && params.DEPLOY_TO_EC2 } }
            steps {
                sshagent(credentials: ['ec2-ssh-key']) {
                    // Pipe deploy/remote_deploy.sh to the server and run it there with the new image tag.
                    sh 'ssh -o StrictHostKeyChecking=accept-new ${EC2_HOST} "bash -s -- ${IMAGE_NAME}:${IMAGE_TAG}" < deploy/remote_deploy.sh'
                }
            }
        }
    }

    post {
        always {
            sh 'docker image rm ${IMAGE_NAME}:test-${IMAGE_TAG} || true'
        }
        success {
            echo "Build ${IMAGE_TAG} passed."
        }
        failure {
            echo "Build ${IMAGE_TAG} failed. Click the red stage to see which step broke."
        }
    }
}
