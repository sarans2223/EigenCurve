# EigenCurve – Hybrid Quantum Machine Learning-Based Network Intrusion Detection System

## Problem Statement

Traditional network intrusion detection systems primarily rely on classical machine learning techniques to identify cyber threats. However, increasing network complexity and evolving attack patterns make detecting sophisticated malicious activities challenging. Inefficient feature selection, high-dimensional network traffic data, and limitations in conventional classification models can affect detection performance. EigenCurve addresses these challenges by exploring hybrid quantum-classical machine learning techniques for intelligent network intrusion detection.

## Description

EigenCurve is a Hybrid Quantum Machine Learning-Based Network Intrusion Detection System designed to identify, classify, and monitor malicious network activities. It integrates classical machine learning and quantum computing techniques to improve intrusion detection. Using PCA-based feature extraction, Random Forest, and quantum classifiers such as Quantum Support Vector Machine (QSVM) and Variational Quantum Classifier (VQC), the system analyses network traffic, identifies suspicious patterns, and detects potential cyberattacks. It also provides an interactive dashboard for threat monitoring, attack classification, and security alerts, exploring the potential of quantum-enhanced intelligence in modern cybersecurity.

## Key Features

- Network traffic analysis to identify suspicious activities.
- PCA-based dimensionality reduction and feature extraction.
- Classical machine learning-based intrusion detection using Random Forest.
- Quantum-based classification using QSVM and VQC.
- Detection and classification of different network attack categories.
- Hybrid classical and quantum model performance comparison.
- Interactive dashboard for threat visualization and monitoring.
- Security alerts for detected malicious network activities.

## Technologies Used

- **Programming Language:** Python
- **Machine Learning:** Scikit-learn
- **Feature Extraction:** Principal Component Analysis (PCA)
- **Classical ML:** Random Forest
- **Quantum Machine Learning:** QSVM, Variational Quantum Classifier (VQC)
- **Quantum Framework:** Qiskit / PennyLane (based on implementation)
- **Dataset:** NSL-KDD
- **Backend:** FastAPI
- **Frontend:** React
- **Data Visualization:** Interactive charts and dashboards

## Tools Used

- Visual Studio Code
- Git and GitHub
- Jupyter Notebook
- Google Colab
- Postman (API testing)
- Figma (UI design, if used)

## Team Members

| Name        | Roll Number  | Role                         |
| ----------- | ------------ | ---------------------------- |
| Saran S     | 7376252IT329 | Team Lead, AI/ML Development |
| Ashmita M   | 7376252IT117 | UI/UX                        |
| Dhanyaa M R | 7376252IT142 | UI/UX                        |
| Pratiba M   | 7376252IT286 | BACKEND                      |

Sachin Akash B J                7376252IT319                     AI/ML  , DATA LEAD

Sushanthi P                        7376252IT363                    Cyber Lead

## How to Run

1. Clone the repository:

   ```bash
   git clone <your-github-repository-url>
   ```

2. Navigate to the project directory:

   ```bash
   cd EigenCurve
   ```

3. Install the required Python dependencies:

   ```bash
   pip install -r requirements.txt
   ```

4. Configure the required environment variables and dataset paths.

5. Start the backend server:

   ```bash
   uvicorn main:app --reload
   ```

6. Start the frontend application:

   ```bash
   npm install
   npm run dev
   ```

7. Open the application in your browser using the local URL displayed by the frontend development server.
