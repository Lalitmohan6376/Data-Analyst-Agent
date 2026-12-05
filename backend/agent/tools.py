import pandas as pd
import seaborn as sns
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import duckdb
from langchain_core.tools import tool
import data_loader

@tool
def run_sql(query: str):
    """Run SQL queries on df using duckdb."""
    df = data_loader.dataset.get("df")
    if df is None:
        return "Error: No dataset loaded."
    try:
        return str(duckdb.query(query).df())
    except Exception as e:
        return str(e)

@tool
def run_code(code: str):
    """Run python analysis code on df."""
    df = data_loader.dataset.get("df")
    if df is None:
        return "Error: No dataset loaded."
    output = []
    def custom_print(*args, **kwargs):
        output.append(" ".join(str(a) for a in args))
    try:
        scope = {"df": df, "pd": pd, "duckdb": duckdb, "print": custom_print}
        stripped = code.strip()
        if "\n" not in stripped and not stripped.startswith("import") and "=" not in stripped and not stripped.startswith("print("):
            val = eval(stripped, scope)
            return str(val)
        exec(code, scope)
        if output:
            return "\n".join(output)
        if "result" in scope:
            return str(scope["result"])
        return "Code executed successfully."
    except Exception as e:
        return str(e)

@tool
def clean_data(code: str):
    """Clean and transform df."""
    df = data_loader.dataset.get("df")
    if df is None:
        return "Error: No dataset loaded."
    try:
        data_loader.save_to_history(df)
        scope = {"df": df.copy(), "pd": pd, "duckdb": duckdb}
        exec(code, scope)
        updated_df = scope.get("df", df)
        data_loader.dataset["df"] = updated_df
        updated_df.to_csv("cleaned.csv", index=False)
        return f"DATA_CLEANED_SUCCESS: Dataset updated to {updated_df.shape[0]} rows and {updated_df.shape[1]} columns."
    except Exception as e:
        return f"Data cleaning error: {str(e)}"

@tool
def create_chart(code: str):
    """Generate and save chart to chart.png."""
    df = data_loader.dataset.get("df")
    if df is None:
        return "Error: No dataset loaded."

    orig_close = matplotlib.pyplot.close
    orig_show = matplotlib.pyplot.show
    orig_barplot = sns.barplot

    def fast_barplot(*args, **kwargs):
        kwargs.setdefault("errorbar", None)
        return orig_barplot(*args, **kwargs)

    try:
        orig_close("all")
        plt.figure(figsize=(9, 5), dpi=110)
        sns.set_theme(style="whitegrid", palette="muted")

        matplotlib.pyplot.close = lambda *args, **kwargs: None
        matplotlib.pyplot.show = lambda *args, **kwargs: None
        sns.barplot = fast_barplot

        scope = {"df": df.copy(deep=False), "plt": plt, "sns": sns, "pd": pd, "duckdb": duckdb}
        exec(code, scope)

        figures = [plt.figure(i) for i in plt.get_fignums()]
        target_fig = None
        for f in reversed(figures):
            if f.axes:
                target_fig = f
                break

        if target_fig is None or not target_fig.axes:
            return "Chart generation error: No plot axes were drawn. Call plt or sns plotting functions."

        for ax in target_fig.axes:
            try:
                sns.despine(ax=ax)
            except Exception:
                pass
        try:
            target_fig.tight_layout()
        except Exception:
            pass
        target_fig.savefig("chart.png", bbox_inches="tight", dpi=110)

        with open("chart.png", "rb") as img_file:
            img_bytes = img_file.read()

        charts = data_loader.dataset.setdefault("charts", {})
        next_id = data_loader.dataset.get("chart_counter", 0) + 1
        data_loader.dataset["chart_counter"] = next_id
        charts[str(next_id)] = img_bytes
        if len(charts) > 8:
            oldest_key = next(iter(charts))
            del charts[oldest_key]
        data_loader.dataset["latest_chart_id"] = str(next_id)
        data_loader.dataset["has_chart"] = True
        return "CHART_CREATED_SUCCESS"
    except Exception as e:
        return f"Chart generation error: {str(e)}"
    finally:
        matplotlib.pyplot.close = orig_close
        matplotlib.pyplot.show = orig_show
        sns.barplot = orig_barplot
        orig_close("all")
