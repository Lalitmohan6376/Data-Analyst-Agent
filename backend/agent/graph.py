from typing import TypedDict, Annotated
from langgraph.graph import StateGraph, START, END
from langgraph.graph.message import add_messages
from agent.chains import analyst_chain
from agent.tools import run_code, create_chart, clean_data, run_sql
from langgraph.prebuilt import ToolNode, tools_condition
from langgraph.checkpoint.memory import MemorySaver
import data_loader

class State(TypedDict):
    messages: Annotated[list,add_messages]

def build_dataset_context():
    df = data_loader.dataset.get("df")
    if df is None:
        return "Status: NO DATASET LOADED. Answer greetings and general questions directly without calling tools."
    fname = data_loader.dataset.get("filename", "dataset")
    cols_summary = ", ".join(f"{c} ({df[c].dtype})" for c in df.columns[:40])
    if len(df.columns) > 40:
        cols_summary += f" ... (+{len(df.columns) - 40} more)"
    sample_rows = str(df.head(2).to_dict(orient="records"))[:500]
    return f"Status: LOADED | File: {fname} | Rows: {len(df)} | Columns ({len(df.columns)}): {cols_summary} | Sample: {sample_rows}"

def analyst_node(state: State):
    msgs = state["messages"][-8:] if len(state["messages"]) > 8 else list(state["messages"])
    while len(msgs) > 1 and getattr(msgs[0], "type", "") == "tool":
        msgs = msgs[1:]
    ctx = build_dataset_context()
    response = analyst_chain.invoke({"messages": msgs, "dataset_context": ctx})
    return {"messages": [response]}

builder = StateGraph(State)

builder.add_node("analyst",analyst_node)
builder.add_node("tools", ToolNode([run_code,create_chart,clean_data,run_sql]))

builder.add_edge(START,"analyst")
builder.add_conditional_edges("analyst", tools_condition)
builder.add_edge("tools","analyst")

checkpointer = MemorySaver()
graph = builder.compile(checkpointer=checkpointer)
