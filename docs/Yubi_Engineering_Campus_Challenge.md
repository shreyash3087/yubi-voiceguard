# Yubi Engineering Campus Challenge: Guidelines & Protocol

*Yubi | Yubi Wealth*

## Selection Philosophy: Architectural & Systems Mastery

We do not evaluate standard algorithmic puzzles or textbook queries. Select one of the five real-world systems engineering problems defined below—extracted directly from our production ecosystem. Engineer a robust solution using any tech stack or tooling of your choice (AI engineering assistants permitted), and prepare to defend your architectural decisions live with our core platform engineering team.

## The 05 Core Problem Statements

1. **High-Precision Bond Pricing Engine:** Construct a deterministic, high-throughput bond pricing engine that handles market data, complex term-sheet conventions, day-count fractions, cash-flow schedules, price elasticity of demand.
2. **Illiquid Asset Valuation & Uncertainty Calibration:** Develop an inference engine to price non-actively traded fixed-income instruments, outputting point estimates accompanied by rigorous, mathematically sound confidence metrics.
3. **Adversarial Market-Making Agent:** Architect an automated market-making agent capable of executing profitable quoting strategies while remaining resilient against adverse selection and toxic order flow.
4. **AI Voice Agent Safety & Invariant Verification:** Establish a rigorous validation framework to continuously audit autonomous voice agents operating at a scale of 100,000 daily calls against policy violations and safety breaches.
5. **Autonomous Portfolio Management System:** Engineer multi-agent systems to execute continuous asset management across 50 distinct client accounts over a simulated two-year horizon with zero compliance breaches or unsuitable trades.

**Bonus Track — The Yubi Market-Making Challenge:** Candidates tackling Problem Statement 3 will automatically enter an open algorithmic trading tournament featuring a real-time leaderboard, culminating in a live final round where your agent trades head-to-head against competing submissions.

## Submission Protocol & Deadlines

- **Hard Cutoff:** Sunday, 5:00 PM IST. Submissions or Git commits registered past this timestamp will be automatically disqualified without review.
- **Submission Channel:** Submit your public (or representative-accessible) GitHub repository link to your assigned campus coordinator on or before Sunday, 5:00 PM IST, explicitly providing:
  1. Candidate Full Name & College Roll Number
  2. Selected Problem Statement Identifier & Title (e.g., Problem 4 – Low-Latency Smart Order Router)
  3. Public GitHub Repository URL (or granted access permissions to designated reviewer handles)
  4. Frozen Target Git Commit SHA (exact commit generated at or prior to Sunday, 5:00 PM IST)

## Repository Architecture Standards

To facilitate automated evaluation and benchmarking, your repository structure must conform to the following schema:

```
yubi-challenge-/
├── README.md        # architectural execution flow, and run commands
├── SUBMISSION.md    # Problem definition, Approach, Technical engineering write-up (conforming to the required template)
├── Dockerfile       # Production container definition or pinned lockfile (Cargo.lock / pyproject.toml)
├── src/             # Modular, enterprise-grade codebase
└── tests/           # Automated suite covering unit, edge-case, and invariant test conditions
```

## Non-Negotiable Technical Mandates

1. **One-Command Execution Routine:** Include a single execution command in README.md (e.g., `make run` or `docker run`) that builds and runs the solution end-to-end on sample evaluation data within 3 minutes.
2. **Strict Dependency Pinning:** Ensure total build reproducibility. Unpinned dependencies or environmental setups that fail during automated container initialization will result in instant failure.
3. **Empirical Proof via Invariant Verification:** Provide automated test suites demonstrating core system invariants (e.g., zero double-fills for Problem 4, exact numerical parity for Problem 7, or absolute compliance boundary enforcement for Problem 10).
4. **Dynamic & Adversarial Generalization:** Hardcoded logic, lookup tables, or over-fitted solutions will be disqualified. Solutions will be executed against out-of-sample data, stress workloads, and live opposing agents.
5. **Codebase Freeze post-5:00 PM IST:** Do not push post-deadline commits to your submitted branch. Evaluation tools check out the exact Git commit SHA submitted at the cutoff.

## SUBMISSION.md Write-Up Specification

Include a concise technical report inside SUBMISSION.md using the schema below (**strict limit: 800 words max**). Our engineering staff will review this document immediately prior to your defense session.

**Submission Header:** [Problem Number & Title]
**Candidate Name:** [Full Name]
**Institution & Roll Identifier:** [College Name | Roll Number]
**GitHub Repository Link:** [URL]
**Target Commit Hash:** [Exact 7-to-40 character SHA]

1. **Problem Definition**
   - Describe your understanding of the problem
2. **Solution Approach with usecase**
   - Step by Step points on Overall solution from the user point of view
   - Decision Trade off & its rationale
3. **User Interface Design wherever applicable**
4. **System Architecture & Technical Approach**
   - Describe your mathematical or domain formulation of the problem.
   - Detail your selection of data structures, algorithms, runtime primitives, or ML frameworks, justifying why they fit the workload performance profile.
5. **Invariants, Concurrency & Edge Conditions**
   - Outline the non-negotiable system invariants guaranteed by your design (e.g., latency bounds, strict financial math conventions, risk ceilings, zero double-allocation).
   - Detail edge cases and adversarial scenarios explicitly targeted in your testing suite.
6. **Empirical Benchmarks & Performance Metrics**
   - Present quantitative benchmarking results (e.g., latency percentiles, throughput speedups, Sharpe ratios, risk-adjusted returns, precision/recall, calibration curves).
   - Explicitly state all environment parameters and baseline data assumptions used.
7. **Trade-Off Analysis & Scalability Limits**
   - Detail explicit architectural trade-offs made (e.g., space complexity vs. processing speed, runtime flexibility vs. compile-time optimization).
   - Identify exact system bottlenecks at 10× throughput/data scale and outline your proposed remediation architecture.
8. **AI Assistance Audit Log (Mandatory)**
   - Specify all LLM engines or AI development utilities utilized during construction.
   - Document at least one instance where AI tools generated flawed logic, incorrect assumptions, or subtle bugs—and explain your technical diagnosis and fix.

## Evaluation Criteria Breakdown

Submissions are rigorously benchmarked across four core engineering pillars:

| # | Pillar | Weight | Key Question |
|---|--------|--------|--------------|
| 1 | **Correctness & System Invariants** | 35% | Does the architecture maintain stability under stress testing, unseen inputs, and edge scenarios without violating safety boundaries? |
| 2 | **Software Engineering Rigor & Maintainability** | 25% | Is the codebase cleanly modularized, fully reproducible, documented, and covered by automated test suites? |
| 3 | **Performance Optimization & Quantitative Depth** | 20% | Are latency reductions, throughput gains, and quantitative estimates statistically validated and resilient under dynamic workloads? |
| 4 | **Technical Defense & Architectural Mastery** | 20% | Can you articulate granular implementation details, defend key engineering trade-offs, and adapt your system live when confronted with modified constraints? |
