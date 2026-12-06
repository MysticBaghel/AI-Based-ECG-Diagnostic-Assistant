# PulseTrace ECG — AI-Based ECG Diagnostic Assistant

An AI-powered ECG screening platform that combines real-time cardiac signal acquisition, digital signal processing, machine learning, and automated medical report generation.

The system supports both hardware-based ECG acquisition and recorded ECG simulation through a unified analysis pipeline.

## Features

- Real-time ECG acquisition and waveform visualization
- AD8232 and ESP32 hardware integration
- Patient and recording session management
- ECG simulation using recorded CSV datasets
- Digital signal processing and R-peak detection
- Heart rate, RR interval and heart rate variability analysis
- Five specialized machine learning models
- Signal quality assessment and artifact detection
- Annotated ECG waveforms with detected cardiac events
- Model evaluation and confusion matrix visualization
- Automated PDF-based ECG screening reports
- JWT-based authentication

## System Architecture

```mermaid
flowchart TD
    A[AD8232 + ESP32] --> C[FastAPI Telemetry Backend]
    B[ECG CSV Simulation] --> C
    C --> D[ECG Signal Processing]
    D --> E[Signal Quality Assessment]
    E --> F[AFib Detection]
    E --> G[PVC Detection]
    E --> H[PAC Detection]
    E --> I[Morphology Classification]
    F --> J[Combined Analysis]
    G --> J
    H --> J
    I --> J
    J --> K[Django REST API]
    K --> L[React Frontend]
    K --> M[PDF Reports]
    C <--> N[(PostgreSQL)]
```

The application uses a dual-backend architecture to separate patient management and application services from ECG telemetry, signal processing, and machine learning inference.

## Machine Learning Models

| Model | Architecture | Purpose |
|---|---|---|
| Signal Quality | Lightweight 1D CNN | Signal artifact and noise detection |
| AFib | Residual CNN + BiGRU | Atrial fibrillation screening |
| PVC | Multi-scale Residual CNN + RR Features | Premature ventricular contraction detection |
| PAC | Multi-scale Residual CNN + RR Features | Premature atrial contraction detection |
| Morphology | 1D ResNet | Cardiac morphology pattern classification |

The morphology model screens for five diagnostic categories:

- NORM — Normal ECG morphology
- MI — Myocardial infarction patterns
- STTC — ST/T-wave change patterns
- CD — Conduction disturbance patterns
- HYP — Hypertrophy patterns

## ECG Processing Pipeline

1. Acquire ECG samples at a target sampling frequency of 250 Hz.
2. Apply model-specific signal preprocessing.
3. Assess signal quality and identify contaminated regions.
4. Detect R-peaks and calculate cardiac measurements.
5. Perform rhythm, beat and morphology classification.
6. Aggregate model outputs into screening findings.
7. Generate an ECG report with waveform strips and measured parameters.

## Model Evaluation

The platform supports:

- Confusion matrices
- Accuracy and balanced accuracy
- Precision, recall and F1-score
- Sensitivity and specificity
- AUROC and average precision
- Held-out test dataset evaluation
- Recording-specific evaluation using ground-truth annotations
- Experimental comparison with and without signal quality gating

Recording-specific evaluation requires independently annotated ECG data.

## Technology Stack

| Layer | Technologies |
|---|---|
| Frontend | React, TypeScript, Vite, uPlot |
| Application Backend | Django, Django REST Framework |
| Telemetry and ML Backend | FastAPI |
| Database | PostgreSQL, SQLite for local development |
| Machine Learning | TensorFlow, Keras |
| Signal Processing | NumPy, SciPy |
| Authentication | JWT |
| Hardware | ESP32, AD8232 |
| Infrastructure | Docker, Docker Compose |
| Communication | REST APIs, WebSockets |

## Repository Structure

```text
AI-Based-ECG-Diagnostic-Assistant/
├── backend/
│   ├── django/
│   └── fastapi/
├── frontend/
├── ml/
├── samples/
├── scripts/
├── simulator/
├── docker/
├── docker-compose.yml
├── .env.example
└── README.md
```

## Getting Started

### Prerequisites

- Python
- Node.js and npm
- PostgreSQL
- Docker and Docker Compose

### Clone the Repository

```bash
git clone https://github.com/MysticBaghel/AI-Based-ECG-Diagnostic-Assistant.git
cd AI-Based-ECG-Diagnostic-Assistant
```

### Environment Configuration

```bash
cp .env.example .env
```

Configure the database credentials, authentication settings,
service URLs and model artifact paths according to your environment.

The repository includes Docker Compose configuration and
supporting scripts for local development.

## Datasets

The machine learning pipeline uses publicly available ECG datasets
from PhysioNet, including:

- PTB-XL ECG Dataset
- MIT-BIH Arrhythmia Database
- MIT-BIH Atrial Fibrillation Database
- MIT-BIH Noise Stress Test Database

## Current Status

Academic research and engineering prototype.

Ongoing development focuses on cross-dataset model generalization,
signal quality reliability, preprocessing consistency and hardware
validation.

## Disclaimer

This project is intended for academic research and educational
purposes. It is not a clinically validated medical device and must
not be used as a substitute for professional medical diagnosis.

## Author

**Gaurav Singh Baghel**

B.Tech — Electronics and Communication Engineering

GitHub: [MysticBaghel](https://github.com/MysticBaghel)
