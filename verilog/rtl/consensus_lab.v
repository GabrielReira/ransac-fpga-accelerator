`timescale 1ns/1ps

module consensus_lab (
    input wire clk,
    input wire clear,

    input wire signed [47:0] a, b, c,
    input wire signed [47:0] threshold,
    input wire signed [47:0] uncertainty_margin,

    input wire signed [47:0] x,
    input wire signed [15:0] y,
    input wire point_valid,
    input wire [11:0] point_index,

    input wire start,
    input wire [12:0] point_count,
    input wire use_samples,
    input wire [11:0] sample0, sample1, sample2,

    output reg busy,
    output reg done,
    output reg uncertain,

    input wire [11:0] read_index,
    output reg read_inlier,
    output reg [31:0] inlier_count,
    output wire is_inlier
);

    localparam IDLE       = 4'd0;
    localparam READ_POINT = 4'd1;
    localparam MUL_A      = 4'd2;
    localparam ADD_B      = 4'd3;
    localparam MUL_Y      = 4'd4;
    localparam ADD_C      = 4'd5;
    localparam SUB_X      = 4'd6;
    localparam ABS_DX     = 4'd7;
    localparam SUB_T      = 4'd8;
    localparam ABS_DIST   = 4'd9;
    localparam EVALUATE   = 4'd10;

    reg [3:0] state;
    reg [11:0] scan_index;
    reg [12:0] total_points;

    // Coeficientes, x e threshold usam 32 bits fracionarios.
    reg signed [47:0] model_a, model_b, model_c;
    reg signed [47:0] model_threshold;
    reg signed [47:0] model_margin;

    reg samples_enabled;
    reg [11:0] saved_sample0, saved_sample1, saved_sample2;

    reg signed [47:0] points_x [0:4095];
    reg signed [15:0] points_y [0:4095];
    reg decisions [0:4095];

    reg signed [47:0] stored_x;
    reg signed [15:0] stored_y;

    // Cada operacao aritmetica termina em um registrador.
    reg signed [63:0] product_a;
    reg signed [63:0] ay_plus_b;
    reg signed [79:0] product_y;
    reg signed [79:0] predicted_x;
    reg signed [80:0] dx;
    reg signed [81:0] residual_magnitude;
    reg signed [81:0] threshold_distance;
    reg signed [81:0] boundary_distance;

    wire accepted;
    wire sample_selected;
    wire near_threshold;
    wire signed [81:0] extended_dx;

    assign is_inlier = (model_threshold > 48'sd0) &&
                       (dx > -model_threshold) &&
                       (dx < model_threshold);

    assign sample_selected = samples_enabled &&
                             (scan_index == saved_sample0 ||
                              scan_index == saved_sample1 ||
                              scan_index == saved_sample2);
    assign accepted = is_inlier || sample_selected;
    assign extended_dx = {dx[80], dx};

    assign near_threshold = (model_threshold > 48'sd0) &&
                            (model_margin >= 48'sd0) &&
                            (boundary_distance <= model_margin);

    always @(posedge clk) begin
        if (point_valid && !busy && !clear && !start) begin
            points_x[point_index] <= x;
            points_y[point_index] <= y;
        end

        stored_x <= points_x[scan_index];
        stored_y <= points_y[scan_index];
    end

    always @(posedge clk) begin
        if (!clear && busy && state == EVALUATE)
            decisions[scan_index] <= accepted;

        read_inlier <= decisions[read_index];
    end

    always @(posedge clk) begin
        if (clear) begin
            state <= IDLE;
            scan_index <= 12'd0;
            total_points <= 13'd0;

            busy <= 1'b0;
            done <= 1'b0;
            uncertain <= 1'b0;
            inlier_count <= 32'd0;

            model_a <= 48'sd0;
            model_b <= 48'sd0;
            model_c <= 48'sd0;
            model_threshold <= 48'sd0;
            model_margin <= 48'sd0;

            samples_enabled <= 1'b0;
            saved_sample0 <= 12'd0;
            saved_sample1 <= 12'd0;
            saved_sample2 <= 12'd0;

            product_a <= 64'sd0;
            ay_plus_b <= 64'sd0;
            product_y <= 80'sd0;
            predicted_x <= 80'sd0;
            dx <= 81'sd0;
            residual_magnitude <= 82'sd0;
            threshold_distance <= 82'sd0;
            boundary_distance <= 82'sd0;
        end else begin
            case (state)
                IDLE: begin
                    if (start && point_count <= 13'd4096) begin
                        model_a <= a;
                        model_b <= b;
                        model_c <= c;
                        model_threshold <= threshold;
                        model_margin <= uncertainty_margin;

                        samples_enabled <= use_samples;
                        saved_sample0 <= sample0;
                        saved_sample1 <= sample1;
                        saved_sample2 <= sample2;

                        total_points <= point_count;
                        scan_index <= 12'd0;
                        inlier_count <= 32'd0;
                        done <= 1'b0;
                        uncertain <= 1'b0;

                        if (point_count == 13'd0) begin
                            busy <= 1'b0;
                            done <= 1'b1;
                        end else begin
                            busy <= 1'b1;
                            state <= READ_POINT;
                        end
                    end
                end

                READ_POINT: begin
                    state <= MUL_A;
                end

                MUL_A: begin
                    product_a <= model_a * stored_y;
                    state <= ADD_B;
                end

                ADD_B: begin
                    ay_plus_b <= product_a + model_b;
                    state <= MUL_Y;
                end

                MUL_Y: begin
                    product_y <= ay_plus_b * stored_y;
                    state <= ADD_C;
                end

                ADD_C: begin
                    predicted_x <= product_y + model_c;
                    state <= SUB_X;
                end

                SUB_X: begin
                    dx <= stored_x - predicted_x;
                    state <= ABS_DX;
                end

                ABS_DX: begin
                    residual_magnitude <= extended_dx < 0 ?
                                          -extended_dx : extended_dx;
                    state <= SUB_T;
                end

                SUB_T: begin
                    threshold_distance <= residual_magnitude - model_threshold;
                    state <= ABS_DIST;
                end

                ABS_DIST: begin
                    boundary_distance <= threshold_distance < 0 ?
                                         -threshold_distance : threshold_distance;
                    state <= EVALUATE;
                end

                EVALUATE: begin
                    // Pontos sorteados sao aceitos diretamente.
                    if (!sample_selected && near_threshold)
                        uncertain <= 1'b1;

                    if (accepted)
                        inlier_count <= inlier_count + 32'd1;

                    if ({1'b0, scan_index} + 13'd1 == total_points) begin
                        busy <= 1'b0;
                        done <= 1'b1;
                        state <= IDLE;
                    end else begin
                        scan_index <= scan_index + 12'd1;
                        state <= READ_POINT;
                    end
                end

                default: begin
                    state <= IDLE;
                    busy <= 1'b0;
                    done <= 1'b0;
                end
            endcase
        end
    end

endmodule