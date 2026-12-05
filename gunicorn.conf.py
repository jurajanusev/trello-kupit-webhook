"""Install the grouped Trello handlers after Gunicorn loads the Flask app."""


def post_worker_init(worker):
    from grouped_todo import install

    install(worker.wsgi)
