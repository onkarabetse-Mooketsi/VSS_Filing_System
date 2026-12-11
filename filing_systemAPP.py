# AUTHOR: ONKARABETSE MOOKETSI
# VSS_Filing_System Application

import logging
import hashlib
import os
from datetime import date
import streamlit as st
import pandas as pd
from supabase import create_client
from psycopg2.extras import DictCursor

import filing_systemDB as db
from filing_systemNaming import build_filename

logger = logging.getLogger(__name__)

st.set_page_config(page_title="Filing System", page_icon="🗂️", layout="wide")

# --- 1. Supabase Setup ---
supabase = create_client(st.secrets["SUPABASE_URL"], st.secrets["SUPABASE_KEY"])
BUCKET_NAME = "filing_documents"

# --- 2. Database Bootstrap ---
# This creates the tables in Supabase if they don't exist
if os.environ.get("FILING_BOOTSTRAP") == "1":
    db.bootstrap()

# --- 3. Real Authentication (Google Login) ---
if not st.user.is_logged_in:
    st.title("VSS Filing System")
    st.info("Please sign in with your authorized Google account to continue.")
    if st.button("Sign in with Google"):
        st.login()
    st.stop()

# Once logged in, get the user's email
user_email = st.user.get("email", "")
email_verified = st.user.get("email_verified", False)

if not user_email or not (
    email_verified is True
    or (isinstance(email_verified, str) and email_verified.lower() == "true")
):
    st.error("Your sign-in did not provide a verified email address. Contact your administrator.")
    st.stop()

# --- 4. Check if User is Authorized in Supabase ---
current_user = db.get_user_by_email(user_email)
if current_user is None:
    st.error("Your account is not authorized to use this filing system. Please contact the administrator to be added.")
    if st.button("Sign out"):
        st.logout()
    st.stop()

# --- 5. Sidebar Navigation ---
can_file = current_user["role"] in {"ADMIN", "FILER"}
page_options = ["📑 Document register", "🗂️ Folder tree"]
if can_file:
    page_options.insert(0, "🗂️ File a document")

with st.sidebar:
    st.header("👤 Signed in as")
    st.write(f'{current_user["full_name"]} ({current_user["role"]})')
    if st.button("Sign out"):
        st.logout()
    st.divider()
    page = st.radio("Navigation", page_options)

companies = db.get_companies()
subfolders = db.get_subfolders()

# ==========================================================
# PAGE 1: FILE A DOCUMENT
# ==========================================================
if page == "🗂️ File a document":
    if not can_file:
        st.error("Your account does not have permission to file documents.")
        st.stop()

    st.title("🗂️ File a document")
    st.caption("Company → Sub-folder → Document → Confirm. Every document is classified by company, function and filer.")

    col1, col2 = st.columns(2)
    with col1:
        comp_label = {f'{c["filing_code"]} - {c["name"]}': c for c in companies}
        chosen_comp = st.selectbox("1. Company *", list(comp_label.keys()))
        company = comp_label[chosen_comp]
    with col2:
        sub_label = {f'{s["code"]} - {s["description"]}': s for s in subfolders}
        chosen_sub = st.selectbox("2. Sub-folder *", list(sub_label.keys()))
        subfolder = sub_label[chosen_sub]

    st.subheader("3. Document details")
    title = st.text_input("Document title *", max_chars=250, placeholder="e.g. SARS Tax Clearance Certificate")
    doc_date = st.date_input("Document date *", value=date.today())
    uploaded = st.file_uploader("Upload file *", type=["pdf", "docx", "doc", "xlsx", "xls", "csv", "png", "jpg", "jpeg", "txt"])
    notes = st.text_area("Notes (optional)", max_chars=1000)

    # Live filename preview
    if title and uploaded:
        ext = uploaded.name.rsplit(".", 1)[-1] if "." in uploaded.name else "bin"
        preview_version = db.next_document_version(
            company["company_id"], subfolder["subfolder_id"],
            title.strip(), doc_date.isoformat(),
        )
        preview = build_filename(
            company["filing_code"], subfolder["code"],
            title, doc_date, ext, version=preview_version,
        )

        folder_name = subfolder["description"].split(" - ")[0].strip()
        folder_name = f'{subfolder["code"]} - {folder_name}'

        cloud_path = f'{company["filing_code"]}/{folder_name}/{preview}'
        st.info(f"**Canonical filename:** `{preview}`\n\n**Destination:** `{cloud_path}`")

    st.divider()
    disabled = not (title and uploaded)
    if st.button("✅ Save to filing system", type="primary", disabled=disabled):
        ext = uploaded.name.rsplit(".", 1)[-1]
        raw = uploaded.getvalue()
        file_hash = hashlib.sha256(raw).hexdigest()

        # Version: ask the DB what version this filing should be
        version = db.next_document_version(
            company["company_id"], subfolder["subfolder_id"],
            title.strip(), doc_date.isoformat(),
        )

        canonical = build_filename(
            company["filing_code"], subfolder["code"],
            title, doc_date, ext, version=version,
        )

        folder_name = subfolder["description"].split(" - ")[0].strip()
        folder_name = f'{subfolder["code"]} - {folder_name}'
        cloud_path = f'{company["filing_code"]}/{folder_name}/{canonical}'

        # POPIA: retention anchor. Default 7 years from doc_date unless overridden.
        # Guard against 29 February -> non-leap target year.
        try:
            retention_until = doc_date.replace(year=doc_date.year + 7).isoformat()
        except ValueError:
            retention_until = doc_date.replace(year=doc_date.year + 7, day=28).isoformat()
        retention_basis = "Internal default: 7 years from document date"

        try:
            supabase.storage.from_(BUCKET_NAME).upload(
                path=cloud_path,
                file=raw,
                file_options={"content-type": uploaded.type},
            )

            doc_id = db.insert_document(
                company_id=company["company_id"],
                subfolder_id=subfolder["subfolder_id"],
                filed_by=current_user["user_id"],
                title=title.strip(),
                file_name=canonical,
                file_path=cloud_path,
                doc_date=doc_date.isoformat(),
                notes=notes,
                version=version,
                file_hash=file_hash,
                retention_until=retention_until,
                retention_basis=retention_basis,
            )

            st.success(
                f"Filed as document #{doc_id} (v{version}): `{canonical}`\n\n"
                f"SHA-256: `{file_hash[:16]}…`"
            )
            st.balloons()

        except Exception as e:
            msg = str(e)
            if "Duplicate" in msg or "already exists" in msg:
                st.error(
                    "A file with this exact name already exists in storage. "
                    "This should be rare now that versioning is enabled — "
                    "reload the page and try again."
                )
            else:
                st.error(f"Upload failed: {e}")

# ==========================================================
# PAGE 2: DOCUMENT REGISTER
# ==========================================================
elif page == "📑 Document register":
    st.title("📑 Document register")
    
    c1, c2, c3, c4 = st.columns([2,3,1,3])
    with c1:
        f_comp = st.selectbox("Company", ["(all)"] + [c["filing_code"] for c in companies])
    with c2:
        sub_options = ["(all)"] + [f'{s["code"]} - {s["description"]}' for s in subfolders]
        f_sub = st.selectbox("Sub-folder", sub_options)
    with c3:
        f_status = st.selectbox("Status", ["(all)", "ACTIVE", "ARCHIVED", "SUPERSEDED"])
    with c4:
        search = st.text_input("Search title / filename", "")

    sub_code_filter = None if f_sub == "(all)" else f_sub.split(" - ")[0]

    rows = db.fetch_register(
        company_code=None if f_comp == "(all)" else f_comp,
        subfolder_code=sub_code_filter,
        status=None if f_status == "(all)" else f_status,
        search=search or None,
    )
    
    if not rows:
        st.info("No documents match those filters yet.")
    else:
        # Shows the Table ---
        df = pd.DataFrame([dict(r) for r in rows])
        cols = [
            "filing_code", "subfolder_code", "title", "doc_date",
            "version", "status", "filed_by", "file_name",
            "file_hash", "subfolder_name", ]
        
        df = df[[c for c in cols if c in df.columns] + [c for c in df.columns if c not in cols]]
        st.dataframe(df, use_container_width=True, hide_index=True)
        st.download_button("⬇️ Export Register as CSV", df.to_csv(index=False), "document_register.csv", "text/csv")

        st.divider()
        
        # The Single Download Section ---
        st.subheader("📥 Download a Document")
        st.write("Select a document from the dropdown below to download it.")
        
        # Creates a dictionary to map the friendly name to the actual row data
        doc_options = {}
        for r in rows:
            # Example label: "KMC | 02 - Compliance | SARS Tax Clearance (2026-02-14)"
            label = f"{r['filing_code']} | {r['subfolder_code']} | {r['title']} ({r['doc_date']})"
            doc_options[label] = r

        # Displays a selectbox
        selected_label = st.selectbox("Select document to download:", ["-- Select a document --"] + list(doc_options.keys()))
        
        # If the users selected a document, show the download button
        if selected_label != "-- Select a document --":
            selected_doc = doc_options[selected_label]
            
            # Generates the secure link
            try:
                signed_url_response = supabase.storage.from_(BUCKET_NAME).create_signed_url(
                    path=selected_doc["file_path"],
                    expires_in=600
                )
                download_url = signed_url_response.get("signedURL")
                
                if download_url:
                    st.success(f"Ready to download: **{selected_doc['file_name']}**")
                    # Displays a download button
                    st.markdown(
                        f'<a href="{download_url}" target="_blank" style="text-decoration: none;">'
                        f'<button style="background-color: #4CAF50; color: white; padding: 10px 20px; border: none; border-radius: 5px; cursor: pointer; font-size: 16px;">'
                        f'⬇️ Click here to Download</button>'
                        f'</a>', 
                        unsafe_allow_html=True
                    )
                else:
                    st.error("Could not generate a download link.")
            except Exception as e:
                st.error(f"Error generating link: {e}")

# ==========================================================
# PAGE 3: FOLDER TREE
# ==========================================================
elif page == "🗂️ Folder tree":
    st.title("🗂️ Folder tree (6 * 16)")
    st.caption("All 96 company * function cells, with live document counts.")
    with db.get_conn() as c:
        cur = c.cursor(cursor_factory=DictCursor)
        cur.execute("""
            SELECT c.filing_code, c.name AS company_name,
                   s.code AS subfolder_code, s.description AS subfolder_name,
                   COUNT(d.document_id) AS doc_count
            FROM company c CROSS JOIN subfolder s
            LEFT JOIN document d ON d.company_id=c.company_id AND d.subfolder_id=s.subfolder_id
            GROUP BY c.filing_code, c.name, s.code, s.description, s.sort_order
            ORDER BY c.filing_code, s.sort_order
        """)
        grid = cur.fetchall()

    companies_list = sorted({r["filing_code"] for r in grid})
    
    subs_list = [(r["subfolder_code"], r["subfolder_name"].split(" - ")[0]) for r in grid if r["filing_code"] == companies_list[0]]
    
    pivot = {c: {s[0]: 0 for s in subs_list} for c in companies_list}
    for r in grid:
        pivot[r["filing_code"]][r["subfolder_code"]] = r["doc_count"]

    df = pd.DataFrame(pivot).T
    df.columns = [f"{code}\n{name}" for code, name in subs_list]
    st.dataframe(df, use_container_width=True)
    st.caption(f"Total documents on file: **{sum(df.values.flatten())}** across **{df.shape[0]}*{df.shape[1]}** cells.")