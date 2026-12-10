pipeline {
    agent any
    options {
        disableConcurrentBuilds()
        skipDefaultCheckout(true)
        timeout(time: 30, unit: 'MINUTES')
        timestamps()
    }
    triggers {
        pollSCM('H/5 * * * *')
    }
    environment {
        CI_PROJECT = "npfs-jenkins-ci-${BUILD_NUMBER}"
    }
    stages {
        stage('Checkout') {
            steps {
                checkout scm
            }
        }
        stage('Docker readiness') {
            steps {
                bat 'docker info'
                bat 'docker compose version'
                bat 'docker compose -p %CI_PROJECT% -f compose.ci.yml config --quiet'
            }
        }
        stage('Backend regression tests') {
            steps {
                bat 'docker compose -p %CI_PROJECT% -f compose.ci.yml up -d --wait ci-db'
                bat 'docker compose -p %CI_PROJECT% -f compose.ci.yml run --rm --build backend-tests'
            }
        }
        stage('Frontend production build') {
            steps {
                bat 'docker compose -p %CI_PROJECT% -f compose.ci.yml run --rm --build frontend-build'
            }
        }
    }
    post {
        always {
            script {
                if (fileExists('compose.ci.yml')) {
                    bat returnStatus: true, script: 'docker compose -p %CI_PROJECT% -f compose.ci.yml down --volumes --remove-orphans'
                }
            }
        }
    }
}
