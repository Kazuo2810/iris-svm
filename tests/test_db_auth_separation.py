import database as db


def test_da1_metadata_contains_only_business_history_tables():
    assert set(db.metadata.tables) == {
        "logs_svm",
        "logs_svm_rbf",
        "logs_svm_poly",
        "logs_svm_sig",
        "logs_svm_opt",
    }
