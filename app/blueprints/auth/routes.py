from functools import wraps

from flask import abort, current_app, flash, redirect, render_template, request, session, url_for
from itsdangerous import BadSignature, URLSafeSerializer
from sqlalchemy import func
from werkzeug.security import check_password_hash, generate_password_hash

from app.blueprints.auth import auth_bp
from app.extensions import db
from app.models import Business, User

# ------------------------Helper function that can be wrapped in another and used everywhere else as @login_required
def login_required(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in first!")
            return redirect(url_for("auth.login"))
        return view_func(*args, **kwargs)
    return wrapped

# ------------------------Same idea as login_required, but only for the business owner
def owner_required(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        user = User.query.get(session["user_id"])
        if user is None or user.role != "owner":
            return redirect(url_for("dashboard.home"))      # staff just land back on their dashboard
        return view_func(*args, **kwargs)
    return login_required(wrapped)       # login_required runs FIRST, so session["user_id"] always exists above


# ------------------------Which business does this DEVICE belong to?
# A signed cookie remembers it for a year, even after logging out. "Signed" means the browser
# can hold it but can't change it without us noticing.
DEVICE_COOKIE = "device_business"
ONE_YEAR = 60 * 60 * 24 * 365

def _device_signer():
    return URLSafeSerializer(current_app.secret_key, salt="device-business")

def set_device_business(response, business_id):
    response.set_cookie(
        DEVICE_COOKIE,
        _device_signer().dumps(business_id),
        max_age=ONE_YEAR,
        httponly=True,          # page JavaScript can't read it
        samesite="Lax",
        # secure=True,          # turn this on once the site runs on https
    )
    return response

def get_device_business_id():
    token = request.cookies.get(DEVICE_COOKIE)
    if not token:
        return None
    try:
        return _device_signer().loads(token)
    except BadSignature:        # the cookie was edited, or is junk
        return None

# ------------------------The landing screen new visitors see first
@auth_bp.route("/welcome")
def welcome():
    if "user_id" in session:
        return redirect(url_for("dashboard.home"))
    return render_template("auth/welcome.html")

# ------------------------The Signup route for creating the user account and business.
@auth_bp.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        business_name = request.form.get("business_name", "").strip()
        owner_name = request.form.get("owner_name", "").strip()
        pin = request.form.get("pin", "")
        confirm_pin = request.form.get("confirm_pin", "")

        if not business_name or not owner_name:
            flash("Business name and your name required!")
            return redirect(url_for("auth.signup"))
        if pin != confirm_pin:
            flash("PIN does not match, please check again!")
            return redirect(url_for("auth.signup"))
        if len(pin) != 4 or not pin.isdigit():
            flash("PIN must be exactly 4 digits!")
            return redirect(url_for("auth.signup"))

        # The name is how a new device finds a business, so two businesses can't share one
        taken = Business.query.filter(func.lower(Business.name) == business_name.lower()).first()
        if taken:
            flash("A business with that name already exists. Please choose a different name.")
            return redirect(url_for("auth.signup"))

        business = Business(name=business_name)
        db.session.add(business)
        db.session.flush()

        owner = User(
            business_id=business.id,
            name=owner_name,
            pin_hash=generate_password_hash(pin),
            role="owner"
        )
        db.session.add(owner)
        db.session.commit()

        session["user_id"] = owner.id
        session["business_id"] = business.id
        flash(f"Welcome {owner_name}! your business is all set up.")
        response = redirect(url_for("dashboard.home"))
        return set_device_business(response, business.id)       # this device now belongs to the new business

    return render_template("auth/signup.html")

# ---------------- Step 0 of login: tell a new device which business it belongs to
@auth_bp.route("/link-device", methods=["GET", "POST"])
def link_device():
    if request.method == "POST":
        name = request.form.get("business_name", "").strip()
        matches = Business.query.filter(func.lower(Business.name) == name.lower()).all() if name else []

        if not matches:
            flash("No business found with that name. Check the spelling.")
            return redirect(url_for("auth.link_device"))
        if len(matches) > 1:
            flash("Two businesses share that name, so this device can't tell them apart yet.")
            return redirect(url_for("auth.link_device"))

        session.clear()                                   # switching business also logs out whoever was signed in
        response = redirect(url_for("auth.login"))
        return set_device_business(response, matches[0].id)

    return render_template("auth/link_device.html")

# ---------------- Step 1 of login: choose who you are (only people from THIS device's business)
@auth_bp.route("/login")
def login():
    business_id = get_device_business_id()
    business = Business.query.get(business_id) if business_id else None

    if business is None:                                         # a new device, or a bad cookie
        return redirect(url_for("auth.link_device"))

    users = User.query.filter_by(business_id=business.id).order_by(User.name).all()
    return render_template("auth/login.html", users=users, business=business)

# ---------------- Step 2 of login: enter the PIN for that person
@auth_bp.route("/login/pin/<int:user_id>", methods=["GET", "POST"])
def login_pin(user_id):
    user = User.query.get_or_404(user_id)

    if user.business_id != get_device_business_id():
        abort(404)               # as far as this device can tell, that person doesn't exist

    if request.method == "POST":
        pin = request.form.get("pin", "")

        if not check_password_hash(user.pin_hash, pin):
            flash("Incorrect PIN")
            return redirect(url_for("auth.login_pin", user_id=user.id))

        session["user_id"] = user.id
        session["business_id"] = user.business_id
        flash(f"Welcome back, {user.name}!")
        response = redirect(url_for("dashboard.home"))
        return set_device_business(response, user.business_id)   # refreshes the one-year timer

    return render_template("auth/login_pin.html", user=user)

@auth_bp.route("/logout")
def logout():
    session.clear()              # logs the person out; the device cookie is separate, so it stays
    flash("You have been logged out.")
    return redirect(url_for("auth.login"))

# ---------------- Owner: see the team
@auth_bp.route("/staff")
@owner_required
def staff_list():
    staff = User.query.filter_by(business_id=session["business_id"]).all()
    staff.sort(key=lambda u: (u.role != "owner", u.name.lower()))   # the owner first, then A to Z
    return render_template("auth/staff_list.html", staff=staff, me=session["user_id"])

# ---------------- Owner: add a staff member
@auth_bp.route("/staff/new", methods=["GET", "POST"])
@owner_required
def new_staff():
    business_id = session["business_id"]

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        pin = request.form.get("pin", "")
        confirm_pin = request.form.get("confirm_pin", "")

        if not name or len(name) > 80:
            flash("Please enter a name of up to 80 characters.")
            return redirect(url_for("auth.new_staff"))

        taken = User.query.filter(
            User.business_id == business_id,
            func.lower(User.name) == name.lower()
        ).first()
        if taken:
            flash(f"Someone named '{name}' already works here. Add a last initial to tell them apart.")
            return redirect(url_for("auth.new_staff"))

        if pin != confirm_pin:
            flash("The PINs don't match, please check again.")
            return redirect(url_for("auth.new_staff"))
        if len(pin) != 4 or not pin.isdigit():
            flash("PIN must be exactly 4 digits.")
            return redirect(url_for("auth.new_staff"))

        person = User(
            business_id=business_id,                 # always the OWNER's business, never taken from the form
            name=name,
            role="staff",                            # always staff: nobody can create an owner from this form
            pin_hash=generate_password_hash(pin)     # the PIN itself is never stored
        )
        db.session.add(person)
        db.session.commit()

        flash(f"{name} added. They can now sign in with their PIN.", "ok")
        return redirect(url_for("auth.staff_list"))

    return render_template("auth/new_staff.html")