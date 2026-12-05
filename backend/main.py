import re
from fastapi import FastAPI, UploadFile, File
from fastapi.responses import FileResponse, Response
from fastapi.middleware.cors import CORSMiddleware
from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Image
from reportlab.lib.styles import getSampleStyleSheet
from data_loader import (
    load_dataset,
    dataset,
    get_data_preview,
    generate_automated_eda,
    undo_transformation
)
from agent.graph import graph

app = FastAPI(title="AI Data Analyst Studio API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

chat_history = []

@app.get("/health")
def health_check():
    return {
        "status": "ok",
        "dataset_loaded": dataset.get("df") is not None
    }

@app.post("/upload")
def upload_file(file: UploadFile = File(...)):
    return load_dataset(file)

@app.get("/data-preview")
def data_preview(page: int = 1, page_size: int = 15):
    return get_data_preview(page=page, page_size=page_size)

@app.get("/eda")
def get_eda():
    return generate_automated_eda()

@app.post("/undo")
def undo():
    return undo_transformation()

@app.post("/reset")
def reset_session():
    dataset["df"] = None
    dataset["filename"] = None
    dataset["history"] = []
    dataset["has_chart"] = False
    dataset["charts"] = {}
    dataset["chart_counter"] = 0
    chat_history.clear()
    return {"success": True}

def is_chart_request(text):
    t = text.lower()
    keywords = ("chart", "plot", "graph", "visual", "pie", "bar", "hist", "scatter", "heatmap", "boxplot", "draw")
    return any(k in t for k in keywords)

def clean_reply_text(text):
    if not text:
        return ""
    cleaned = re.sub(r"!\[[^\]]*\]\([^\)]*\)", "", str(text))
    lines = []
    for line in cleaned.splitlines():
        if "|" in line:
            fixed_line = re.sub(r"<\s*br\s*/?\s*>", " • ", line, flags=re.IGNORECASE)
            fixed_line = re.sub(r"\s*•\s*•\s*", " • ", fixed_line)
            lines.append(fixed_line)
        else:
            lines.append(re.sub(r"<\s*br\s*/?\s*>", "\n", line, flags=re.IGNORECASE))
    cleaned = "\n".join(lines)
    cleaned = re.sub(r"</?\s*(?:p|div|span|ul|ol|li|b|strong|i|em|h[1-6])\b[^>]*>", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()

@app.post("/chat")
def chat(data: dict):
    user_message = str(data.get("message") or "").strip()
    thread_id = data.get("thread_id", "default_session")
    dataset["has_chart"] = False

    if not user_message:
        return {
            "reply": "Please enter a question or message.",
            "has_chart": False,
            "chart_url": None,
            "cleaned_ready": False,
            "can_undo": len(dataset.get("history", [])) > 1,
            "dataset_loaded": dataset.get("df") is not None,
            "error": None
        }

    try:
        result = graph.invoke(
            {"messages": [("user", user_message)]},
            config={"configurable": {"thread_id": thread_id}, "recursion_limit": 8}
        )
        if dataset.get("df") is not None and not dataset.get("has_chart") and is_chart_request(user_message):
            result = graph.invoke(
                {"messages": [("user", f"Call create_chart right now to plot this request (aggregate to <= 12 categories/points): {user_message}")]},
                config={"configurable": {"thread_id": thread_id + "_retry"}, "recursion_limit": 8}
            )
    except Exception as e:
        if dataset.get("has_chart"):
            chart_id = dataset.get("latest_chart_id")
            chat_history.append({"query": user_message, "reply": "Visualization generated:"})
            return {
                "reply": "Here is the visualization generated from your data:",
                "has_chart": True,
                "chart_url": f"/chart/{chart_id}" if chart_id else "/chart.png",
                "cleaned_ready": False,
                "can_undo": len(dataset.get("history", [])) > 1,
                "dataset_loaded": dataset.get("df") is not None,
                "error": None
            }
        return {
            "reply": f"Analysis encountered a temporary issue: {str(e)}",
            "has_chart": False,
            "chart_url": None,
            "cleaned_ready": False,
            "can_undo": len(dataset.get("history", [])) > 1,
            "dataset_loaded": dataset.get("df") is not None,
            "error": None
        }

    is_cleaned = False
    for msg in result["messages"]:
        content = str(getattr(msg, "content", ""))
        if "DATA_CLEANED_SUCCESS" in content:
            is_cleaned = True

    reply_content = result["messages"][-1].content
    if not reply_content:
        for msg in reversed(result["messages"]):
            if getattr(msg, "content", None):
                reply_content = msg.content
                break
    if not reply_content:
        if dataset.get("has_chart"):
            reply_content = "Generated visualization based on your query."
        else:
            reply_content = "Analysis executed successfully on the active dataset."

    reply_content = clean_reply_text(reply_content)
    chat_history.append({"query": user_message, "reply": reply_content})
    has_chart = dataset.get("has_chart", False)
    chart_id = dataset.get("latest_chart_id")

    return {
        "reply": reply_content,
        "has_chart": has_chart,
        "chart_url": f"/chart/{chart_id}" if has_chart and chart_id else None,
        "cleaned_ready": is_cleaned,
        "can_undo": len(dataset.get("history", [])) > 1,
        "dataset_loaded": dataset.get("df") is not None,
        "error": None
    }

@app.get("/chart/{chart_id}")
def get_chart_by_id(chart_id: str):
    charts = dataset.get("charts", {})
    img_bytes = charts.get(chart_id)
    if img_bytes:
        return Response(content=img_bytes, media_type="image/png")
    return {"error": "No chart found"}

@app.get("/chart.png")
def get_chart():
    charts = dataset.get("charts", {})
    latest_id = dataset.get("latest_chart_id")
    if latest_id and latest_id in charts:
        return Response(content=charts[latest_id], media_type="image/png")
    if not dataset.get("has_chart"):
        return {"error": "No chart found"}
    try:
        with open("chart.png", "rb") as f:
            pass
        return FileResponse("chart.png", media_type="image/png")
    except Exception:
        return {"error": "No chart found"}

@app.get("/download-cleaned")
def download_cleaned():
    df = dataset.get("df")
    if df is None:
        return {"error": "No dataset available"}
    df.to_csv("cleaned.csv", index=False)
    return FileResponse("cleaned.csv", media_type="text/csv", filename="cleaned_dataset.csv")

@app.get("/export-report")
def export_report():
    df = dataset.get("df")
    if df is None:
        return {"error": "No dataset available"}

    report_file = "report.pdf"
    doc = SimpleDocTemplate(report_file, pagesize=letter, leftMargin=40, rightMargin=40, topMargin=40, bottomMargin=40)
    styles = getSampleStyleSheet()
    story = [] 

    story.append(Paragraph("AI Data Analyst - Executive Summary", styles["Heading1"]))
    story.append(Spacer(1, 10))

    fname = str(dataset.get("filename", "Active Dataset"))
    meta_text = f"Dataset: <b>{fname}</b> | Total Rows: <b>{len(df)}</b> | Columns: <b>{len(df.columns)}</b>"
    story.append(Paragraph(meta_text, styles["Normal"]))
    story.append(Spacer(1, 15))

    if dataset.get("has_chart"):
        try:
            with open("chart.png", "rb") as f:
                pass
            story.append(Paragraph("<b>Featured Visualization:</b>", styles["Heading2"]))
            story.append(Spacer(1, 8))
            story.append(Image("chart.png", width=460, height=240))
            story.append(Spacer(1, 15))
        except Exception:
            pass

    story.append(Paragraph("<b>Analysis Log:</b>", styles["Heading2"]))
    story.append(Spacer(1, 8))

    if not chat_history:
        story.append(Paragraph("No queries logged in this session.", styles["Normal"]))
    else:
        for idx, item in enumerate(chat_history[-8:], 1):
            q_text = f"<b>Q{idx}:</b> {item['query']}"
            r_text = f"<b>Insight:</b> {item['reply'][:600]}"
            story.append(Paragraph(q_text, styles["Normal"]))
            story.append(Spacer(1, 4))
            story.append(Paragraph(r_text, styles["Normal"]))
            story.append(Spacer(1, 10))

    doc.build(story)
    return FileResponse(report_file, media_type="application/pdf", filename="executive_report.pdf")
