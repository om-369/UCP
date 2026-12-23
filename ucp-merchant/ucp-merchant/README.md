<h1>A minimal UCP merchant implementation</h1>
<section>
This project demonstrates a minimal working version of the UCP on the merchant side.
It uses the ucp-sdk to obtain the pydantic models required to conform with the protocol.

Requirements are listed in the .toml file.
Project uses uv.
</section>
<h5>Files </h5>
<ul>
    <li><code>discovery_profile.json</code> - Shows services & capabilities as required by the protocol schema, not exhaustive</li>
    <li><code>ucp_server</code> - FastAPI server exposing a route for discovery & 2 other routes for product lookup</li>
</ul>
<h3>To run</h3>
<p>Either run the main file directly in your IDE or use <code>uv run uvicorn ucp_server:app --reload</code></p>
<p>For local use with the UCP Client backend, start this merchant on port 8000 before the client.
Its discovery profile advertises the MCP endpoint for the host serving the profile, allowing the client
to search products, load product details, manage carts and checkouts through this local merchant.</p>
