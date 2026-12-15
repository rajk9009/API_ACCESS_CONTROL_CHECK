"""Legacy Flask service (static-analysis example only; not run in the demo)."""
from flask import Blueprint, Flask, abort, jsonify
from flask_login import current_user, login_required

from .models import Document, Patient
from .security import admin_required

app = Flask(__name__)
admin = Blueprint("admin", __name__, url_prefix="/admin")


@app.route("/health")
def health():
    return jsonify(ok=True)


@app.route("/patients/<int:patient_id>")
@login_required
def get_patient(patient_id):
    # FLAW: no ownership/care-team check
    return jsonify(Patient.query.get_or_404(patient_id).to_dict())


@app.route("/documents/<int:doc_id>", methods=["GET", "DELETE"])
@login_required
def document(doc_id):
    doc = Document.query.get_or_404(doc_id)
    if doc.owner_id != current_user.id:
        abort(404)
    return jsonify(doc.to_dict())


@admin.route("/audit-log")
def audit_log():
    # FLAW: no authentication on an admin blueprint route
    return jsonify([])


@admin.route("/users/<int:user_id>/reset-password", methods=["POST"])
@login_required
@admin_required
def reset_password(user_id):
    return jsonify(reset=user_id)


app.register_blueprint(admin, url_prefix="/api")
