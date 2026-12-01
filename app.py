
import os
import csv
import io
import math
from datetime import datetime, timezone
from flask import Flask, render_template, request, redirect, url_for, Response, abort
from flask_sqlalchemy import SQLAlchemy
import secrets
from flask import abort

app = Flask(__name__)
# Application access protection
@app.before_request
def require_auth():
    username = os.environ.get("APP_USERNAME")
    password = os.environ.get("APP_PASSWORD")

    # Allow local testing without authentication
    if not username or not password:
        if os.environ.get("RENDER"):
            abort(503, "Authentication is not configured")
        return

    auth = request.authorization

    if (
        auth
        and auth.type == "basic"
        and secrets.compare_digest(
            (auth.username or "").encode(), username.encode()
        )
        and secrets.compare_digest(
            (auth.password or "").encode(), password.encode()
        )
    ):
        return

    return Response(
        "Authentication required",
        401,
        {"WWW-Authenticate": 'Basic realm="MetricsMinds"'}
    )

# Database configuration
database_url = os.environ.get("DATABASE_URL", "sqlite:///local.db")

if database_url.startswith("postgres://"):
    database_url = database_url.replace(
        "postgres://", "postgresql://", 1
    )

app.config["SQLALCHEMY_DATABASE_URI"] = database_url
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {
    "pool_pre_ping": True
}

db = SQLAlchemy(app)

AGENTS = ["ChatGPT", "Gemini", "Claude"]

TASKS = [
    "Research Paper Information Retrieval",
    "Sales Data Analysis",
    "Python Code Debugging",
    "College Timetable Generation",
    "Invoice PDF to JSON"
]


# Database model
class Execution(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    agent = db.Column(db.String(50), nullable=False)
    task = db.Column(db.String(150), nullable=False)
    execution_time = db.Column(db.Float, nullable=False)
    status = db.Column(db.String(20), nullable=False)
    cost = db.Column(db.Float, nullable=True)
    errors = db.Column(db.Text, default="")
    created_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc)
    )


# Validate form data
def read_form():
    agent = request.form.get("agent")
    task = request.form.get("task")
    status = request.form.get("status")

    try:
        execution_time = float(request.form["execution_time"])
        raw_cost = request.form.get("cost", "").strip()
        cost = float(raw_cost) if raw_cost else None
    except (ValueError, KeyError):
        abort(400, "Invalid numerical values")

    if (
        agent not in AGENTS
        or task not in TASKS
        or status not in ["Success", "Failure"]
        or not math.isfinite(execution_time)
        or execution_time < 0
        or (cost is not None and (
            not math.isfinite(cost) or cost < 0
        ))
    ):
        abort(400, "Invalid execution details")

    return {
        "agent": agent,
        "task": task,
        "execution_time": execution_time,
        "status": status,
        "cost": cost,
        "errors": request.form.get("errors", "")
    }


# Dashboard
@app.route("/")
def index():
    records = Execution.query.order_by(
        Execution.id.desc()
    ).all()

    total = len(records)

    successful = sum(
        1 for r in records if r.status == "Success"
    )

    success_rate = round(
        successful / total * 100, 2
    ) if total else 0

    avg_time = round(
        sum(r.execution_time for r in records) / total, 2
    ) if total else 0

    total_cost = round(
        sum(r.cost for r in records if r.cost is not None), 4
    )

    comparison = []

    for agent in AGENTS:
        runs = [r for r in records if r.agent == agent]
        count = len(runs)

        successes = sum(
            1 for r in runs if r.status == "Success"
        )

        comparison.append({
            "agent": agent,
            "runs": count,
            "success_rate": round(
                successes / count * 100, 2
            ) if count else 0,
            "avg_time": round(
                sum(r.execution_time for r in runs) / count, 2
            ) if count else 0
        })

    return render_template(
        "index.html",
        records=records,
        total=total,
        success_rate=success_rate,
        avg_time=avg_time,
        total_cost=total_cost,
        comparison=comparison,
        agents=AGENTS,
        tasks=TASKS
    )


# Add execution
@app.route("/add", methods=["POST"])
def add():
    record = Execution(**read_form())

    db.session.add(record)
    db.session.commit()

    return redirect(url_for("index"))


# Edit execution
@app.route("/edit/<int:id>", methods=["GET", "POST"])
def edit(id):
    record = db.get_or_404(Execution, id)

    if request.method == "POST":
        for key, value in read_form().items():
            setattr(record, key, value)

        db.session.commit()
        return redirect(url_for("index"))

    return render_template(
        "edit.html",
        record=record,
        agents=AGENTS,
        tasks=TASKS
    )


# Delete execution
@app.route("/delete/<int:id>", methods=["POST"])
def delete(id):
    record = db.get_or_404(Execution, id)

    db.session.delete(record)
    db.session.commit()

    return redirect(url_for("index"))


# Export execution records
@app.route("/export")
def export():
    records = Execution.query.all()

    output = io.StringIO()
    writer = csv.writer(output)

    writer.writerow([
        "ID", "Agent", "Task", "Execution Time (s)",
        "Status", "Cost (USD)", "Errors", "Date"
    ])

    for r in records:
        errors = r.errors or ""

        # Prevent spreadsheet formula injection
        if errors.lstrip().startswith(("=", "+", "-", "@")):
            errors = "'" + errors

        writer.writerow([
            r.id,
            r.agent,
            r.task,
            r.execution_time,
            r.status,
            r.cost,
            errors,
            r.created_at
        ])

    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={
            "Content-Disposition":
            "attachment; filename=benchmark_results.csv"
        }
    )


# Create database tables
with app.app_context():
    db.create_all()


if __name__ == "__main__":
    app.run()
