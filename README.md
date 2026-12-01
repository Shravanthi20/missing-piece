# Missing Piece – AI-Powered Service Parts Shortage Resolver Agent

**No service bay should sit idle waiting for a part.**

Missing Piece is an AI-powered automotive service management agent designed to identify stalled vehicle repairs, locate missing spare parts across dealership networks and external suppliers, and intelligently reschedule service bays to minimize operational delays.

The system combines Large Language Models (LLMs), optimization algorithms, and automated workflows to help dealership service managers make faster, cost-effective decisions while keeping technicians productive and customers informed.

## Problem Statement

Automotive service centers frequently experience repair delays because required spare parts are unavailable in their local inventory.

When a technician discovers a missing component, service advisors often have to manually contact multiple suppliers, compare prices, verify delivery timelines, and coordinate alternative schedules.

This leads to:

- Increased service bay idle time and reduced workshop productivity.
- Delayed vehicle deliveries and dissatisfied customers.
- Manual coordination between dealerships, suppliers, and service advisors.
- Higher operational costs due to inefficient sourcing decisions.
- Poor utilization of available technicians and service bays.

A single missing component can disrupt an entire repair schedule.

**Missing Piece addresses this problem by automating the process of identifying, sourcing, and resolving parts shortages.**

## Our Solution

Missing Piece introduces an intelligent AI agent that follows three major stages:

### 1. SPOT – Detect stalled repairs

The system continuously monitors repair orders, inventory availability, technician notes, and upcoming service bookings.

- Compares scheduled repair requirements against available inventory.
- Identifies missing components before they significantly delay repairs.
- Analyzes technician notes using an LLM to identify repair blockers.
- Matches repair orders with vehicle details and VIN information.
- Flags stalled repairs for immediate attention.

### 2. SOURCE – Find the best replacement option

Once a missing component is identified, the agent searches available inventory across sister dealerships, external suppliers, and approved alternatives.

Each available option is evaluated using:

- Part compatibility with the vehicle.
- Part price and delivery charges.
- Estimated delivery time.
- Expected service bay idle time.
- Customer waiting costs.

Rather than choosing the cheapest part, Missing Piece identifies the option with the lowest overall operational cost.

**Cost Optimization Formula:**

Total Cost = Part Cost + Delivery Cost + (Idle Bay Hours × Cost per Idle Hour) + Customer Waiting Cost

For example:

| Parameter | Sister Store | Supplier A |
|---|---:|---:|
| Part + Delivery | $210 | $180 |
| Delivery Time | 1 hour | 4 hours |
| Idle Bay Cost | $125 | $500 |
| Customer Waiting Cost | $0 | $50 |
| **Total Cost** | **$335** | **$730** |

Although Supplier A offers a cheaper component, sourcing from the sister dealership saves $395 in total operational costs.

### 3. RE-PLAN – Optimize service bay schedules

Once the best sourcing option is identified, the system determines how to utilize the affected service bay while waiting for the missing component.

- Moves waiting jobs into available service slots.
- Reschedules existing repair appointments.
- Fills no-show appointment gaps.
- Accommodates walk-in service requests.
- Updates service schedules and estimated vehicle delivery times.
- Generates customer notifications about schedule changes.

This ensures that technicians and service bays remain productive even when parts are unavailable.

## Key Features

- **AI-Powered Repair Monitoring:** Identifies stalled repair orders by analyzing technician notes and inventory data.
- **Intelligent Part Sourcing:** Searches sister dealerships, external suppliers, and approved alternatives.
- **VIN-Based Compatibility:** Validates vehicle model, manufacturing year, and engine specifications before recommending parts.
- **Cost-Aware Decision Making:** Ranks sourcing options based on total operational cost rather than component price alone.
- **Automated Service Scheduling:** Optimizes bay allocation and reschedules waiting jobs.
- **Human-in-the-Loop Approval:** Requires explicit service manager approval before executing operational changes.
- **Customer Notifications:** Generates updated repair timelines and customer messages.
- **Audit Logging:** Records decisions, recommendations, approvals, and actions for transparency.

## System Architecture

Missing Piece follows a hybrid AI and optimization architecture.

### Architecture Overview

1. **Data Integration Layer**
   - Repair orders and vehicle information.
   - Inventory and stock availability.
   - Supplier information and delivery estimates.
   - Technician notes and shift schedules.
   - Service bay availability.

2. **AI Agent Layer**
   - Uses an LLM with tool-calling capabilities.
   - Interprets technician notes.
   - Identifies repair blockers.
   - Invokes inventory, sourcing, and scheduling tools.
   - Explains recommendations in natural language.
   - Generates customer notification drafts.

3. **Optimization Layer**
   - Uses deterministic mathematical calculations for cost evaluation.
   - Uses OR-Tools for scheduling and resource allocation.
   - Validates part compatibility.
   - Evaluates delivery timelines and service bay utilization.

4. **Approval Layer**
   - Presents recommended sourcing and scheduling decisions.
   - Displays cost comparisons and explanations.
   - Waits for service manager approval before executing actions.

5. **Execution Layer**
   - Places approved part orders.
   - Updates service bay schedules.
   - Sends customer notifications.
   - Records all executed actions.

**Core Principle:** Mathematics decides. AI explains. Humans approve. The system executes.

## Technology Stack

| Component | Technology |
|---|---|
| Backend | Python, FastAPI |
| AI Agent | LLM with Tool Calling |
| Optimization | Google OR-Tools |
| Task Queue | Redis |
| Frontend | React |
| Database | PostgreSQL |
| Vehicle Compatibility | NHTSA VIN Decoder |

## Important Edge Cases

Missing Piece is designed to handle real-world dealership scenarios:

- **Partial Part Availability:** If brake pads are available but rotors are missing, only the missing components are sourced.
- **Incorrect Part Compatibility:** Every recommended part is validated against the vehicle's VIN, model, year, and engine specifications.
- **Duplicate Orders:** Stock reservation and unique order keys prevent duplicate sourcing requests.
- **Missing or Delayed Supplier Information:** Unknown delivery estimates are flagged rather than assumed.
- **Late Deliveries:** The scheduling engine recalculates the service plan when delivery timelines change.
- **AI Service Unavailability:** The deterministic optimization engine can continue ranking sourcing options and replanning schedules even if the AI layer is unavailable.

## Prototype Workflow

The prototype demonstrates three primary screens:

**Screen 1 – Stuck**
- A technician records a water pump leakage in repair order RO #4521.
- The system identifies the missing component.
- Bay 3 is flagged as blocked.

**Screen 2 – Found**
- The agent identifies available sourcing options.
- Sister dealership and supplier options are compared.
- The system recommends the lowest total-cost option.
- The service manager reviews the recommendation.

**Screen 3 – Moving**
- The manager approves the recommendation.
- The service bay schedule is updated.
- An alternative job is moved into the available slot.
- The customer receives an updated delivery estimate.

## Expected Impact

The following figures represent illustrative projections from our proposed three-store scenario, not measured production results.

| Metric | Expected Impact |
|---|---|
| Service Bay Idle Time | 60% recovery of stalled bay time |
| Additional Service Revenue | Up to $35,100/month across three stores |
| Technician Productivity | Approximately 280 additional productive hours/month |
| Customer Experience | Faster updates and more reliable delivery estimates |

These projections are based on the assumptions described in our project proposal and will be evaluated through simulated repair scenarios.

## Validation Strategy

The system will be evaluated using 50 simulated parts-shortage scenarios.

Each scenario will be replayed using:

1. The conventional manual sourcing and scheduling approach.
2. The Missing Piece AI-powered workflow.

The following metrics will be compared:

- Total service bay idle hours.
- Percentage of customer delivery promises met.
- Average cost per repair resolution.
- Time required to generate a resolution plan.
- Accuracy of technician note interpretation.
- Scheduling efficiency and resource utilization.

## Development Roadmap

| Timeline | Planned Deliverables |
|---|---|
| Weeks 1–2 | Dealer data model, VIN compatibility, cost-scoring engine, OR-Tools scheduler |
| Weeks 3–4 | LLM agent, tool integration, no-show handling, walk-in scheduling, inventory suggestions |
| Weeks 5–6 | Manager approval interface, audit logs, scenario testing, and live demonstration |

## Future Scope

- Integration with real dealership management systems (DMS).
- Real-time supplier inventory and delivery tracking.
- Predictive identification of frequently unavailable spare parts.
- Demand forecasting and proactive inventory recommendations.
- Multi-dealership coordination and large-scale deployment.
- Advanced analytics for service center performance.

## Team – ImaginAI

**Shravanthi S**  
**Saravana Priyaa C R**

Amrita Vishwa Vidyapeetham

**Theme:** Theme 1 – AI & Automation  
**Event:** TEK-QUBIT: Women of Impact 2026

---

## Local Development Setup (Day 0)

### 1. Database (PostgreSQL)

Option A — Using Docker:
```bash
cp .env.example .env
# Set POSTGRES_PASSWORD in .env to a strong local-only password.
docker compose up -d postgres
```

After starting PostgreSQL, copy `backend/.env.example` to `backend/.env` and set
`DATABASE_URL` to use the same password. For local PostgreSQL, create a database
named `missing_piece` and set the appropriate `DATABASE_URL` in `backend/.env`.

### 2. Backend (FastAPI)

```bash
cd backend
pip install -r requirements.txt
cp .env.example .env
# Seed the 3-store, 12-bay, 6-tech, 30-part, 3-supplier, 20-RO dataset:
python seed.py
# Start the API server:
uvicorn main:app --reload --port 8000
```

Run backend tests:
```bash
cd backend
set PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
pytest -v
```

### 3. Frontend (React + Vite)

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` in your browser. Vite proxies `/notes`, `/stalls`, `/checks`, `/plans`, `/bays`, `/events`, `/audit`, and `/scenarios` to `http://localhost:8000`.

---

*Missing Piece – Making every service bay count.*
